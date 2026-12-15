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
PUBLIC_URL = os.getenv("PUBLIC_URL", "http://localhost:8080").rstrip("/")

IMAGE_URL = "https://media.discordapp.net/ephemeral-attachments/1582238201496469696/1582238219888496762/92661742-9EBF-43E4-8C82-07E71F5713DD.png?ex=6b22ae6c&is=6b215cec&hm=480991b9a40f014e3c24661b53187bde4355950dacb853c4ac21c614a58228d1&format=webp&quality=lossless&width=1280&height=733"

COLOR_GOLD = 0xFFE600
COLOR_GREEN = 0x4ADE80
COLOR_RED = 0xFF3B3B
COLOR_BLUE = 0x5865F2
COLOR_GRAY = 0x2B2D31

intents = discord.Intents.default()
intents.message_content = True
intents.members = True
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


# ---------- Bouton Générer mon site ----------
class GenSiteView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="🌐 Générer mon site", style=discord.ButtonStyle.primary, custom_id="gen_site_btn")
    async def gen(self, itx, btn):
        existing = D.get_site_by_user(itx.user.id)
        if existing:
            url = f"{PUBLIC_URL}/u/{existing['slug']}"
            return await itx.response.send_message(f"Tu as déjà un site : {url}", ephemeral=True)

        base = itx.user.name.lower()
        slug = "".join(c for c in base if c.isalnum() or c == "_")[:20] or "user"
        original = slug
        i = 1
        while D.slug_exists(slug):
            slug = f"{original}{i}"
            i += 1

        guild = itx.guild
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            itx.user: discord.PermissionOverwrite(view_channel=True, send_messages=True),
            guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True),
        }
        try:
            ch = await guild.create_text_channel(f"🌐-{slug}", overwrites=overwrites, reason="Site perso")
        except Exception as e:
            return await itx.response.send_message(f"Erreur création salon : {e}", ephemeral=True)

        D.create_site(slug, itx.user.id, ch.id)
        url = f"{PUBLIC_URL}/u/{slug}"

        emb = discord.Embed(
            title="✅ Ton site personnel est prêt !",
            description=f"Ton lien : **{url}**\n\nTous les numéros envoyés sur ton site arriveront **ici**, dans ce salon privé.",
            color=COLOR_GREEN,
        )
        emb.add_field(name="🔗 Lien", value=f"`{url}`", inline=False)
        emb.add_field(name="📥 Réception", value="Les numéros arriveront dans ce salon.", inline=False)
        await ch.send(embed=emb)
        await itx.response.send_message(f"✅ Salon créé : {ch.mention}\nTon lien : {url}", ephemeral=True)


class TimeView(discord.ui.View):
    def __init__(self, user_id: int):
        super().__init__(timeout=None)
        self.user_id = user_id
    def render(self) -> discord.Embed:
        t = D.get_time(self.user_id)
        now = time.time()
        acc_left = max(0, t["access_end"] - now)
        return discord.Embed(title="Statut de l'accès", description=f"Temps restant: `{fmt_counter(acc_left)}`", color=COLOR_GREEN)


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
                if role in member.roles:
                    try: await member.remove_roles(role)
                    except: pass
                continue
            if t["access_end"] <= now:
                if role in member.roles:
                    try: await member.remove_roles(role)
                    except: pass
                continue
            if role not in member.roles:
                try: await member.add_roles(role)
                except: pass


# ---------- COMMANDE /free ----------
@bot.tree.command(name="free", description="Poste le panneau pour générer un site gratuit")
async def free(itx):
    emb = discord.Embed(
        description=(
            "## <:blue_butterfly1:1582236036841345104> ・ VERSION GRATUITE\n\n"
            "### <a:website:1582128117311344670> 〃 Génère ton site gratuitement\n"
            "*Crée ton propre site web en 1 clic et profite pleinement de ton site depuis ton salon privé.*\n"
            "### <a:rocket_forge:1582128120893546607> 〃 Conditions d’accès\n"
            "- *Avoir 10 invitations valides sur le serveur.*\n"
            "### <a:question_mark91:1582128112974434546> 〃 Fonctionnement\n"
            "*Une fois les conditions remplies, clique sur Générer mon site. Un salon privé sera automatiquement créé pour accéder à ton site.*"
        ),
        color=COLOR_GOLD,
    )
    emb.set_image(url=IMAGE_URL)
    emb.set_footer(text="Voici un exemple d’un site gratuit ci-dessus ⬆️")
    await itx.response.send_message(embed=emb, view=GenSiteView())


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
