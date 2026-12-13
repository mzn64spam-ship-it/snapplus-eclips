import os
import time
import re
import discord
from discord import app_commands
from discord.ext import commands, tasks
from dotenv import load_dotenv
import database as D

load_dotenv()
D.init_db()

TOKEN = os.getenv("MODO_BOT_TOKEN")
GUILD = int(os.getenv("ADMIN_GUILD_ID", "0"))
ROLE_BUYER = int(os.getenv("ROLE_ADMIN_ID", "0"))
OWNER = int(os.getenv("OWNER_ID", "0"))

COLOR_GOLD = 0xFFE600
COLOR_GREEN = 0x4ADE80
COLOR_RED = 0xFF3B3B
COLOR_BLUE = 0x5865F2
COLOR_GRAY = 0x2B2D31

intents = discord.Intents.default()
bot = commands.Bot(command_prefix="!", intents=intents)

def parse_duration(s: str) -> int:
    s = s.strip().lower()
    units = {"d": 86400, "j": 86400, "h": 3600, "m": 60, "s": 1}
    total = 0
    for v, u in re.findall(r"(\d+)\s*([djhms])", s):
        total += int(v) * units[u]
    return total

def fmt_counter(sec: float) -> str:
    sec = int(max(0, sec))
    if sec <= 0: return "0s"
    d, sec = divmod(sec, 86400)
    h, sec = divmod(sec, 3600)
    m, s = divmod(sec, 60)
    if d: return f"{d}j {h:02d}h {m:02d}m"
    if h: return f"{h}h {m:02d}m {s:02d}s"
    if m: return f"{m}m {s:02d}s"
    return f"{s}s"

class TimeView(discord.ui.View):
    def __init__(self, user_id: int):
        super().__init__(timeout=None)
        self.user_id = user_id
    def render(self) -> discord.Embed:
        t = D.get_time(self.user_id)
        now = time.time()
        acc_left = max(0, t["access_end"] - now)
        emb = discord.Embed(title="Statut de l'accès", description=f"Temps restant: `{fmt_counter(acc_left)}`", color=COLOR_GREEN)
        return emb

@tasks.loop(seconds=5)
async def tick():
    now = time.time()
    fa = int(D.get_meta("freezeall", "0") or 0)
    for guild in bot.guilds:
        role = guild.get_role(ROLE_BUYER)
        if not role: continue
        for t in D.all_times():
            if t["access_end"] == 0 and t["freeze_end"] == 0: continue
            member = guild.get_member(t["user_id"])
            if not member: continue
            if fa == 1 or t["frozen"]:
                if role in member.roles: await member.remove_roles(role)
                continue
            if t["access_end"] <= now:
                if role in member.roles: await member.remove_roles(role)
                continue
            if role not in member.roles:
                await member.add_roles(role)

@bot.tree.command(name="addtime", description="Ajoute du temps d'accès")
async def addtime(itx, temps: str, utilisateur: discord.Member):
    if itx.user.id != OWNER: return await itx.response.send_message("❌ Owner uniquement.", ephemeral=True)
    dur = parse_duration(temps)
    t = D.get_time(utilisateur.id)
    now = time.time()
    new_acc = (t["access_end"] if t["access_end"] > now else now) + dur
    D.set_time(utilisateur.id, access_end=new_acc)
    await itx.response.send_message("✅ Temps ajouté.", ephemeral=True)

@bot.event
async def on_ready():
    print("Bot modo prêt:", bot.user)
    guild = discord.Object(id=GUILD)
    bot.tree.copy_global_to(guild=guild)
    await bot.tree.sync(guild=guild)
    if not tick.is_running(): tick.start()
