from __future__ import annotations

import logging

import discord
from discord import app_commands

from apogee.models import JobMessage
from app.jobs import publish

log = logging.getLogger("apogee-bot")

intents = discord.Intents.default()
intents.message_content = True
intents.messages = True
intents.dm_messages = True

bot = discord.Client(intents=intents)
tree = app_commands.CommandTree(bot)


def _prompt_from_message(message: discord.Message) -> str | None:
    if message.author.bot or bot.user is None:
        return None
    raw = message.content or ""
    mentioned = bot.user in message.mentions
    is_dm = message.guild is None
    if not (is_dm or mentioned):
        return None
    text = raw.replace(f"<@{bot.user.id}>", "").replace(f"<@!{bot.user.id}>", "").strip()
    return text or None


def _enqueue(user_id: str, text: str, channel_id: str, message_id: str | None) -> None:
    job = JobMessage.create(
        user_id=user_id,
        message=text,
        discord_channel_id=channel_id,
        discord_message_id=message_id,
    )
    publish(job)


@bot.event
async def on_ready() -> None:
    log.info("discord connected as %s id=%s", bot.user, bot.user.id if bot.user else None)
    try:
        synced = await tree.sync()
        log.info("synced %s slash commands", len(synced))
    except Exception:
        log.exception("slash command sync failed")


@bot.event
async def on_message(message: discord.Message) -> None:
    text = _prompt_from_message(message)
    if not text:
        return
    try:
        async with message.channel.typing():
            _enqueue(str(message.author.id), text, str(message.channel.id), str(message.id))
    except Exception:
        log.exception("failed to enqueue discord message")
        try:
            await message.reply("Couldn't queue that. Try again in a moment.")
        except discord.HTTPException:
            pass


@tree.command(name="ask", description="Ask Apogee")
@app_commands.describe(prompt="What should Apogee do?")
async def ask(interaction: discord.Interaction, prompt: str) -> None:
    await interaction.response.defer(thinking=True)
    try:
        _enqueue(
            str(interaction.user.id),
            prompt,
            str(interaction.channel_id),
            None,
        )
        await interaction.followup.send("On it — I'll reply in this channel.")
    except Exception:
        log.exception("failed to enqueue slash command")
        await interaction.followup.send("Couldn't queue that.")
