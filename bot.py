"""Single-server Discord voice logger. Run with: python bot.py"""

import logging
import os
import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import discord
from dotenv import load_dotenv

from storage import SessionStore

ROOT = Path(__file__).resolve().parent
WIB = timezone(timedelta(hours=7), 'WIB')
log = logging.getLogger('voice_logger')


def read_config():
    load_dotenv(ROOT / '.env', override=False)
    token = os.environ.get('DISCORD_TOKEN', '').strip()
    channel = os.environ.get('LOG_CHANNEL_ID', '').strip()
    if not token or token == 'paste_your_bot_token_here':
        raise ValueError('Isi DISCORD_TOKEN di .env dengan token bot dari Discord Developer Portal.')
    if not channel.isascii() or not channel.isdecimal() or not 0 < int(channel) < 2**63:
        raise ValueError('LOG_CHANNEL_ID harus berupa ID text channel Discord yang valid.')
    return token, int(channel)


def timestamp(value):
    if value is None:
        return 'Tidak diketahui (bot belum memantau)'
    return datetime.fromtimestamp(value, WIB).strftime('%d-%m-%Y %H:%M:%S WIB')


def duration(start, end):
    if start is None or end is None:
        return 'Tidak diketahui'
    if end < start:
        return 'Tidak valid (jam komputer berubah)'
    hours, seconds = divmod(end - start, 3600)
    minutes, seconds = divmod(seconds, 60)
    return f'{hours} jam {minutes} menit {seconds} detik'


def session_embed(row, *, joined):
    user = discord.utils.escape_markdown(row['user_name'])
    channel = discord.utils.escape_markdown(row['channel_name'])
    embed = discord.Embed(
        title='Masuk voice' if joined else 'Keluar voice',
        description=f"{user} (ID: {row['user_id']})\nChannel: {channel} (ID: {row['channel_id']})",
        colour=discord.Colour.green() if joined else discord.Colour.red(),
    )
    embed.add_field(name='Masuk', value=timestamp(row['joined_at']), inline=False)
    if not joined:
        embed.add_field(name='Keluar', value=timestamp(row['left_at']) if row['left_at'] is not None else 'Tidak diketahui (sesi terputus)', inline=False)
        embed.add_field(name='Durasi', value=duration(row['joined_at'], row['left_at']), inline=False)
        if row['end_reason'] == 'move':
            embed.set_footer(text='Pindah ke voice channel lain')
        elif row['left_at'] is None:
            embed.set_footer(text='Sebagian event terlewat; waktu keluar tidak dapat dipastikan')
    elif row['joined_at'] is None:
        embed.set_footer(text=f"Pertama terpantau: {timestamp(row['observed_at'])}")
    return embed


class VoiceLogger(discord.Client):
    def __init__(self, channel_id, store):
        intents = discord.Intents.none()
        intents.guilds = True
        intents.voice_states = True
        super().__init__(intents=intents, allowed_mentions=discord.AllowedMentions.none(), max_messages=None)
        self.channel_id = channel_id
        self.store = store
        self.log_channel = None
        self.tracking = False
        self.exit_code = 0

    async def send_log(self, *, content=None, embed=None):
        try:
            await self.log_channel.send(content=content, embed=embed)
        except (discord.HTTPException, OSError):
            log.exception('Gagal mengirim log Discord. Data sesi tetap tersimpan di SQLite.')

    async def on_ready(self):
        channel = self.get_channel(self.channel_id)
        if not isinstance(channel, discord.TextChannel):
            log.error('LOG_CHANNEL_ID tidak menunjuk text channel server yang dapat diakses bot.')
            self.exit_code = 1
            await self.close()
            return
        permissions = channel.permissions_for(channel.guild.me)
        if not (permissions.view_channel and permissions.send_messages and permissions.embed_links):
            log.error('Bot perlu View Channel, Send Messages, dan Embed Links di text channel log.')
            self.exit_code = 1
            await self.close()
            return
        self.log_channel = channel
        await self.reconcile()

    async def reconcile(self):
        guild = self.log_channel.guild
        if guild.unavailable:
            self.tracking = False
            return
        now = int(time.time())
        interrupted = self.store.interrupt(guild.id, now, 'restart_or_reconnect')
        present = 0
        # No awaits until the snapshot is saved, so live events cannot interleave database changes.
        for channel in [*guild.voice_channels, *guild.stage_channels]:
            for member in channel.members:
                if member.bot:
                    continue
                self.store.transition(guild.id, member.id, member.display_name, None, (channel.id, channel.name), now, known_join=False)
                present += 1
        self.tracking = True
        log.info('Memantau server %s (ID %s); %s user sudah di voice.', guild.name, guild.id, present)
        await self.send_log(content=(
            f'Voice logger aktif — {timestamp(now)}. '
            f'{present} user sudah di voice (jam masuk tidak diketahui). '
            f'{interrupted} sesi sebelumnya ditandai terputus. '
            'Mute/deafen diabaikan; akun bot tidak dicatat.'
        ))

    async def on_disconnect(self):
        self.suspend('connection_lost')

    async def on_resumed(self):
        if self.log_channel:
            await self.reconcile()

    def suspend(self, reason):
        if not self.tracking:
            return
        self.tracking = False
        if self.log_channel:
            count = self.store.interrupt(self.log_channel.guild.id, int(time.time()), reason)
            if count:
                log.warning('%s sesi ditandai terputus: %s', count, reason)

    async def on_guild_unavailable(self, guild):
        if self.log_channel and guild.id == self.log_channel.guild.id:
            self.suspend('guild_unavailable')

    async def on_guild_available(self, guild):
        if self.log_channel and guild.id == self.log_channel.guild.id and not self.tracking:
            # A fresh guild object replaces the old cache after an outage.
            self.log_channel = guild.get_channel(self.channel_id)
            if self.log_channel:
                await self.reconcile()

    async def on_voice_state_update(self, member, before, after):
        if not self.tracking or member.bot or member.guild.id != self.log_channel.guild.id:
            return
        if before.channel == after.channel:
            return
        previous = (before.channel.id, before.channel.name) if before.channel else None
        current = (after.channel.id, after.channel.name) if after.channel else None
        closed, opened = self.store.transition(
            member.guild.id, member.id, member.display_name,
            previous, current, int(time.time()),
        )
        for row, joined in [(closed, False), (opened, True)]:
            if row is not None:
                await self.send_log(embed=session_embed(row, joined=joined))

    async def on_error(self, event_method, *args, **kwargs):
        log.exception('Event %s gagal.', event_method)
        if isinstance(sys.exception(), sqlite3.Error):
            log.error('Penyimpanan gagal; bot dihentikan agar tidak terus berjalan tanpa mencatat.')
            self.exit_code = 1
            await self.close()


def main():
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s: %(message)s')
    try:
        token, channel_id = read_config()
    except ValueError as error:
        raise SystemExit(str(error)) from None
    store = SessionStore(ROOT / 'data' / 'voice.sqlite3')
    client = VoiceLogger(channel_id, store)
    try:
        client.run(token, log_handler=None)
    except discord.LoginFailure:
        raise SystemExit('Token bot tidak valid. Periksa DISCORD_TOKEN; jangan gunakan client secret.') from None
    finally:
        try:
            client.suspend('shutdown')
        finally:
            store.close()
    return client.exit_code


if __name__ == '__main__':
    raise SystemExit(main())
