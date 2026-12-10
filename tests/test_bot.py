import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import discord

from bot import VoiceLogger, duration, read_config, session_embed, timestamp
from storage import SessionStore


class ConfigAndFormattingTests(unittest.TestCase):
    @patch('bot.load_dotenv')
    def test_missing_invalid_and_valid_config(self, load):
        for values in [{}, {'DISCORD_TOKEN': 'secret'}, {'DISCORD_TOKEN': 'secret', 'LOG_CHANNEL_ID': '-1'},
                       {'DISCORD_TOKEN': 'secret', 'LOG_CHANNEL_ID': 'abc'},
                       {'DISCORD_TOKEN': 'secret', 'LOG_CHANNEL_ID': str(2**64)}]:
            with patch.dict(os.environ, values, clear=True), self.assertRaises(ValueError):
                read_config()
        with patch.dict(os.environ, {'DISCORD_TOKEN': 'secret', 'LOG_CHANNEL_ID': '123456789012345678'}, clear=True):
            self.assertEqual(read_config(), ('secret', 123456789012345678))

    def test_wib_unknown_and_clock_changes(self):
        self.assertEqual(timestamp(0), '01-01-1970 07:00:00 WIB')
        self.assertIn('Tidak diketahui', timestamp(None))
        self.assertEqual(duration(0, 3661), '1 jam 1 menit 1 detik')
        self.assertEqual(duration(None, 100), 'Tidak diketahui')
        self.assertIn('Tidak valid', duration(200, 100))


class BotTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.store = SessionStore(Path(self.folder.name) / 'voice.sqlite3')
        self.client = VoiceLogger(100, self.store)
        self.guild = SimpleNamespace(id=1, name='Test', unavailable=False, voice_channels=[], stage_channels=[], me=object())
        self.channel = Mock(spec=discord.TextChannel)
        self.channel.guild = self.guild
        self.channel.send = AsyncMock()
        self.channel.permissions_for.return_value = SimpleNamespace(view_channel=True, send_messages=True, embed_links=True)
        self.client.get_channel = Mock(return_value=self.channel)
        self.member = SimpleNamespace(id=2, display_name='Test @everyone **bold**', bot=False, guild=self.guild)
        self.voice = SimpleNamespace(id=10, name='General', members=[self.member])
        self.guild.voice_channels = [self.voice]

    async def asyncTearDown(self):
        await self.client.close()
        self.store.close()
        self.folder.cleanup()

    def rows(self):
        return self.store.db.execute('SELECT * FROM sessions ORDER BY id').fetchall()

    async def change(self, before, after):
        await self.client.on_voice_state_update(self.member, SimpleNamespace(channel=before), SimpleNamespace(channel=after))

    async def test_startup_snapshot_leave_move_and_bot_filter(self):
        self.assertFalse(self.client.intents.members)
        self.assertFalse(self.client.intents.message_content)
        self.assertTrue(self.client.intents.voice_states)
        await self.client.on_ready()
        self.assertTrue(self.client.tracking)
        self.assertIsNone(self.rows()[0]['joined_at'])
        self.channel.send.reset_mock()
        await self.change(self.voice, self.voice)
        self.channel.send.assert_not_awaited()
        await self.change(self.voice, None)
        self.assertEqual(self.channel.send.await_count, 1)
        embed = self.channel.send.call_args.kwargs['embed']
        self.assertIn('Tidak diketahui', embed.fields[0].value)
        self.assertIn('\\*\\*bold\\*\\*', embed.description)
        await self.change(None, self.voice)
        other = SimpleNamespace(id=11, name='Other')
        await self.change(self.voice, other)
        self.assertEqual(len(self.rows()), 3)
        self.assertEqual(self.rows()[1]['end_reason'], 'move')
        self.assertEqual(self.rows()[2]['channel_id'], 11)
        self.member.bot = True
        await self.change(other, None)
        self.assertIsNone(self.rows()[2]['closed_at'])

    async def test_disconnect_resume_does_not_claim_offline_duration(self):
        await self.client.on_ready()
        await self.client.on_disconnect()
        self.assertFalse(self.client.tracking)
        self.assertEqual(self.rows()[0]['end_reason'], 'connection_lost')
        await self.change(self.voice, None)
        self.assertEqual(len(self.rows()), 1)
        await self.client.on_resumed()
        self.assertTrue(self.client.tracking)
        self.assertEqual(len(self.rows()), 2)
        self.assertIsNone(self.rows()[1]['joined_at'])
        await self.change(self.voice, None)
        self.assertEqual(self.rows()[1]['end_reason'], 'leave')

    async def test_failed_discord_send_keeps_session_in_sqlite(self):
        await self.client.on_ready()
        self.channel.send.side_effect = OSError('offline')
        with self.assertLogs('voice_logger', level='ERROR'):
            await self.change(self.voice, None)
        self.assertIsNotNone(self.rows()[0]['left_at'])

    async def test_guild_outage_reconciles_with_replacement_cache(self):
        await self.client.on_ready()
        with self.assertLogs('voice_logger', level='WARNING'):
            await self.client.on_guild_unavailable(self.guild)
        self.assertFalse(self.client.tracking)
        self.assertEqual(self.rows()[0]['end_reason'], 'guild_unavailable')
        replacement = SimpleNamespace(
            id=1, name='Test', unavailable=False, voice_channels=[self.voice],
            stage_channels=[], get_channel=Mock(return_value=self.channel),
        )
        self.channel.guild = replacement
        await self.client.on_guild_available(replacement)
        self.assertTrue(self.client.tracking)
        self.assertIsNone(self.rows()[1]['joined_at'])

    async def test_other_servers_are_ignored(self):
        await self.client.on_ready()
        self.member.guild = SimpleNamespace(id=99)
        await self.change(self.voice, None)
        self.assertIsNone(self.rows()[0]['closed_at'])

    async def test_missing_channel_or_permission_stops_bot(self):
        self.client.get_channel.return_value = None
        with self.assertLogs('voice_logger', level='ERROR'):
            await self.client.on_ready()
        self.assertEqual(self.client.exit_code, 1)
        self.assertFalse(self.client.tracking)

    async def test_missing_embed_permission_stops_bot(self):
        self.channel.permissions_for.return_value.embed_links = False
        with self.assertLogs('voice_logger', level='ERROR'):
            await self.client.on_ready()
        self.assertEqual(self.client.exit_code, 1)

    async def test_sqlite_failure_is_fatal(self):
        with patch.object(self.client, 'close', new_callable=AsyncMock) as close:
            try:
                raise sqlite3.OperationalError('disk full')
            except sqlite3.Error:
                with self.assertLogs('voice_logger', level='ERROR'):
                    await self.client.on_error('on_voice_state_update')
            close.assert_awaited_once()
        self.assertEqual(self.client.exit_code, 1)

    async def test_interrupted_embed_does_not_report_known_leave(self):
        await self.client.on_ready()
        self.store.interrupt(1, 1000, 'connection_lost')
        embed = session_embed(self.rows()[0], joined=False)
        self.assertIn('terputus', embed.fields[1].value)
        self.assertEqual(embed.fields[2].value, 'Tidak diketahui')


if __name__ == '__main__':
    unittest.main()
