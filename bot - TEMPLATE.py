import discord
from discord import app_commands
from discord.ext import commands
import yt_dlp
import asyncio
from collections import deque

# ─── CONFIGURACIÓN ───────────────────────────────────────────────────────────
TOKEN = "AAAAAAAAAAAAAAAA"   # Reemplaza con tu token de Discord
# ──────────────────────────────────────────────────────────────────────────────

intents = discord.Intents.default()
intents.message_content = True

bot = commands.Bot(command_prefix="!", intents=intents)
tree = bot.tree  # Árbol de slash commands

# Cola de canciones por servidor: {guild_id: deque([{title, url}])}
queues: dict[int, deque] = {}

YDL_OPTIONS = {
    "format": "bestaudio/best",
    "noplaylist": False,
    "quiet": True,
    "no_warnings": True,
    "default_search": "ytsearch",
    "source_address": "0.0.0.0",
}

FFMPEG_OPTIONS = {
    "before_options": "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5",
    "options": "-vn",
}


# ─── HELPERS ──────────────────────────────────────────────────────────────────

def get_queue(guild_id: int) -> deque:
    if guild_id not in queues:
        queues[guild_id] = deque()
    return queues[guild_id]


async def search_youtube(query: str) -> dict | None:
    loop = asyncio.get_event_loop()
    with yt_dlp.YoutubeDL(YDL_OPTIONS) as ydl:
        try:
            if not query.startswith("http"):
                query = f"ytsearch:{query}"
            info = await loop.run_in_executor(None, lambda: ydl.extract_info(query, download=False))
            if "entries" in info:
                info = info["entries"][0]
            return {
                "title": info["title"],
                "url": info["url"],
                "webpage_url": info.get("webpage_url", "")
            }
        except Exception as e:
            print(f"Error buscando: {e}")
            return None


def play_next(interaction: discord.Interaction):
    queue = get_queue(interaction.guild.id)
    voice_client = interaction.guild.voice_client

    if queue and voice_client:
        song = queue.popleft()
        source = discord.FFmpegPCMAudio(song["url"], **FFMPEG_OPTIONS)
        voice_client.play(
            source,
            after=lambda e: (print(f"Error: {e}") if e else None) or play_next(interaction)
        )
        asyncio.run_coroutine_threadsafe(
            interaction.channel.send(f"🎵 Reproduciendo: **{song['title']}**"),
            bot.loop
        )
    elif voice_client:
        asyncio.run_coroutine_threadsafe(
            interaction.channel.send("✅ Cola vacía. ¡Agrega más canciones con `/play`!"),
            bot.loop
        )


# ─── EVENTOS ──────────────────────────────────────────────────────────────────

@bot.event
async def on_ready():
    await tree.sync()  # Registra los slash commands en Discord
    print(f"✅ Bot conectado como {bot.user} (ID: {bot.user.id})")
    print(f"✅ Slash commands sincronizados")
    print("─" * 40)


# ─── SLASH COMMANDS ───────────────────────────────────────────────────────────

@tree.command(name="play", description="Reproduce una canción desde YouTube (nombre o URL)")
@app_commands.describe(cancion="Nombre de la canción o URL de YouTube")
async def play(interaction: discord.Interaction, cancion: str):
    if not interaction.user.voice:
        return await interaction.response.send_message("❌ Debes estar en un canal de voz primero.", ephemeral=True)

    voice_channel = interaction.user.voice.channel
    voice_client = interaction.guild.voice_client

    if voice_client is None:
        await voice_channel.connect()
    elif voice_client.channel != voice_channel:
        await voice_client.move_to(voice_channel)

    await interaction.response.send_message(f"🔍 Buscando: **{cancion}**...")
    song = await search_youtube(cancion)

    if not song:
        return await interaction.edit_original_response(content="❌ No se encontró la canción. Intenta con otro título o URL.")

    voice_client = interaction.guild.voice_client
    queue = get_queue(interaction.guild.id)

    if voice_client.is_playing() or voice_client.is_paused():
        queue.append(song)
        await interaction.edit_original_response(content=f"➕ Agregado a la cola: **{song['title']}** (posición #{len(queue)})")
    else:
        source = discord.FFmpegPCMAudio(song["url"], **FFMPEG_OPTIONS)
        voice_client.play(
            source,
            after=lambda e: (print(f"Error: {e}") if e else None) or play_next(interaction)
        )
        await interaction.edit_original_response(content=f"🎵 Reproduciendo: **{song['title']}**")


@tree.command(name="skip", description="Salta la canción actual")
async def skip(interaction: discord.Interaction):
    voice_client = interaction.guild.voice_client
    if not voice_client or not voice_client.is_playing():
        return await interaction.response.send_message("❌ No hay nada reproduciéndose.", ephemeral=True)
    voice_client.stop()
    await interaction.response.send_message("⏭️ Canción saltada.")


@tree.command(name="pause", description="Pausa la reproducción")
async def pause(interaction: discord.Interaction):
    voice_client = interaction.guild.voice_client
    if voice_client and voice_client.is_playing():
        voice_client.pause()
        await interaction.response.send_message("⏸️ Pausado.")
    else:
        await interaction.response.send_message("❌ No hay nada reproduciéndose.", ephemeral=True)


@tree.command(name="resume", description="Reanuda la reproducción")
async def resume(interaction: discord.Interaction):
    voice_client = interaction.guild.voice_client
    if voice_client and voice_client.is_paused():
        voice_client.resume()
        await interaction.response.send_message("▶️ Reanudado.")
    else:
        await interaction.response.send_message("❌ No hay nada pausado.", ephemeral=True)


@tree.command(name="stop", description="Detiene la música y limpia la cola")
async def stop(interaction: discord.Interaction):
    voice_client = interaction.guild.voice_client
    if voice_client:
        get_queue(interaction.guild.id).clear()
        voice_client.stop()
        await interaction.response.send_message("⏹️ Música detenida y cola limpiada.")
    else:
        await interaction.response.send_message("❌ No estoy en ningún canal de voz.", ephemeral=True)


@tree.command(name="queue", description="Muestra la cola de canciones")
async def show_queue(interaction: discord.Interaction):
    queue = get_queue(interaction.guild.id)
    if not queue:
        return await interaction.response.send_message("📭 La cola está vacía.")

    lines = [f"`{i+1}.` {song['title']}" for i, song in enumerate(queue)]
    embed = discord.Embed(
        title="🎶 Cola de canciones",
        description="\n".join(lines),
        color=discord.Color.blurple()
    )
    await interaction.response.send_message(embed=embed)


@tree.command(name="clear", description="Limpia la cola sin detener la canción actual")
async def clear_queue(interaction: discord.Interaction):
    get_queue(interaction.guild.id).clear()
    await interaction.response.send_message("🧹 Cola limpiada.")


@tree.command(name="leave", description="Desconecta el bot del canal de voz")
async def leave(interaction: discord.Interaction):
    voice_client = interaction.guild.voice_client
    if voice_client:
        get_queue(interaction.guild.id).clear()
        await voice_client.disconnect()
        await interaction.response.send_message("👋 Desconectado.")
    else:
        await interaction.response.send_message("❌ No estoy en ningún canal de voz.", ephemeral=True)


bot.run(TOKEN)
