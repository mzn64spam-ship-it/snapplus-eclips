import os
import time
import re
import io
import asyncio
import discord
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

PENDING_CLOSE = {}
INVITE_CACHE = {}

intents = discord.Intents.default()
intents.message_content = True
intents.members = True
bot = commands.Bot(command_prefix="+", intents=intents, help_command=None)


def in_guild(ctx) -> bool:
    return ctx.guild is not None and ctx.guild.id == GUILD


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


def make_progress_image(count: int, target: int = 10) -> bytes:
    # Génère une image PNG simple avec une barre de progression sans dépendance externe (PIL)
    # On utilise un PNG 1x1 étiré si PIL n'est pas dispo, sinon une vraie barre.
    try:
        from PIL import Image, ImageDraw
        w, h = 600, 200
        img = Image.new("RGB", (w, h), (8, 8, 0))
        d = ImageDraw.Draw(img)
        d.rectangle([0, 0, w, h], fill=(8, 8, 0), outline=(255, 230, 0), width=4)
        bar_x, bar_y, bar_w, bar_h = 50, 110, 500, 40
        d.rectangle([bar_x, bar_y, bar_x + bar_w, bar_y + bar_h], fill=(30, 30, 10), outline=(255, 230, 0), width=2)
        pct = min(1.0, count / target)
        d.rectangle([bar_x + 2, bar_y + 2, bar_x + 2 + int((bar_w - 4) * pct), bar_y + bar_h - 2], fill=(255, 230, 0))
        d.text((50, 40), "INVITATIONS", fill=(255, 230, 0))
        d.text((50, 70), f"{count} / {target}", fill=(255, 255, 255))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        buf.seek(0)
        return buf.read()
    except Exception:
        # Fallback : renvoie une image 1x1 noire
        return b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb4\x00\x00\x00\x00IEND\xaeB`\x82"


class GenSiteView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="🌐 Générer mon site", style=discord.ButtonStyle.primary, custom_id="gen_site_btn")
    async def gen(self, itx, btn):
        if itx.guild is None or itx.guild.id != GUILD:
            return await itx.response.send_message("❌ Ce bouton n'est disponible que sur le serveur officiel.", ephemeral=True)

        role = itx.guild.get_role(ROLE_BUYER)
        has_role = role is not None and role in itx.user.roles

        count = D.get_invites(itx.user.id)
        target = 10

        # Si pas le rôle buyer : on vérifie les invitations
        if not has_role:
            if count < target:
                img_bytes = make_progress_image(count, target)
                emb = discord.Embed(
                    title="❌ Conditions non remplies",
                    description=f"Tu n'as pas encore **{target} invitations valides**.\n\n**Progression :** `{count}/{target}`",
                    color=COLOR_RED,
                )
                file = discord.File(io.BytesIO(img_bytes), filename="progress.png")
                emb.set_image(url="attachment://progress.png")
                return await itx.response.send_message(embed=emb, file=file, ephemeral=True)
            else:
                # Il a atteint 10, on lui donne le rôle Buyer automatiquement
                try:
                    await itx.user.add_roles(role, reason="10 invitations atteintes")
                except Exception as e:
                    print("Erreur add role buyer:", e)
                await itx.response.defer(ephemeral=True)

        existing = D.get_site_by_user(itx.user.id)
        if existing:
            url = f"{PUBLIC_URL}/u/{existing['slug']}"
            if existing.get("closed") == 1:
                return await itx.followup.send(f"Ton site est actuellement supprimé. Contacte un admin pour le réactiver : {url}", ephemeral=True)
            return await itx.followup.send(f"Tu as déjà un site : {url}", ephemeral=True)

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
            return await itx.followup.send(f"Erreur création salon : {e}", ephemeral=True)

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
        await itx.followup.send(f"✅ Salon créé : {ch.mention}\nTon lien : {url}", ephemeral=True)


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
        if guild.id != GUILD:
            continue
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


@bot.event
async def on_member_join(member):
    # Détecte l'invitation utilisée pour compter les invites
    try:
        if member.guild.id != GUILD:
            return
        invites = await member.guild.invites()
        # Compare avec le cache précédent
        for inv in invites:
            old = INVITE_CACHE.get(inv.code, 0)
            if inv.uses > old:
                # C'est cette invitation qui a été utilisée
                inviter = inv.inviter
                if inviter:
                    D.add_invite(inviter.id, 1)
                INVITE_CACHE[inv.code] = inv.uses
                break
    except Exception as e:
        print("[invite] erreur:", e)


@bot.event
async def on_invite_create(invite):
    if invite.guild and invite.guild.id == GUILD:
        INVITE_CACHE[invite.code] = invite.uses or 0


@bot.command(name="free")
async def free(ctx):
    if not in_guild(ctx):
        return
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
    await ctx.send(embed=emb, view=GenSiteView())


@bot.command(name="addtime")
async def addtime(ctx, temps: str, utilisateur: discord.Member):
    if not in_guild(ctx):
        return
    if ctx.author.id != OWNER:
        return await ctx.send("❌ Owner uniquement.")
    dur = parse_duration(temps)
    t = D.get_time(utilisateur.id)
    now = time.time()
    new_acc = (t["access_end"] if t["access_end"] > now else now) + dur
    D.set_time(utilisateur.id, access_end=new_acc)
    await ctx.send("✅ Temps ajouté.")


@bot.command(name="invites")
async def invites_cmd(ctx, utilisateur: discord.Member = None):
    if not in_guild(ctx):
        return
    target = utilisateur or ctx.author
    count = D.get_invites(target.id)
    img_bytes = make_progress_image(count, 10)
    emb = discord.Embed(
        title=f"📨 Invitations de {target.display_name}",
        description=f"**{count}/10** invitations valides.",
        color=COLOR_GOLD if count < 10 else COLOR_GREEN,
    )
    file = discord.File(io.BytesIO(img_bytes), filename="progress.png")
    emb.set_image(url="attachment://progress.png")
    await ctx.send(embed=emb, file=file)


@bot.command(name="close")
async def close(ctx):
    if not in_guild(ctx):
        return
    ch_id = ctx.channel.id
    if ch_id in PENDING_CLOSE:
        return await ctx.send("⏳ Une suppression de ce ticket est déjà en cours. Tape `+unclose` pour annuler.")

    msg = await ctx.send("🗑️ **Suppression du ticket dans 5s...** (tape `+unclose` pour annuler)")

    async def do_delete():
        try:
            for remaining in (4, 3, 2, 1):
                await asyncio.sleep(1)
                await msg.edit(content=f"🗑️ **Suppression du ticket dans {remaining}s...** (tape `+unclose` pour annuler)")
            await ctx.channel.delete(reason="Ticket fermé via +close")
        except asyncio.CancelledError:
            pass
        except Exception as e:
            print("[close] Erreur suppression :", e)
        finally:
            PENDING_CLOSE.pop(ch_id, None)

    PENDING_CLOSE[ch_id] = asyncio.create_task(do_delete())


@bot.command(name="unclose")
async def unclose(ctx):
    if not in_guild(ctx):
        return
    ch_id = ctx.channel.id
    task = PENDING_CLOSE.pop(ch_id, None)
    if not task:
        return await ctx.send("❌ Aucune suppression en cours sur ce ticket.")
    task.cancel()
    await ctx.send("✅ Suppression du ticket annulée.")


@bot.command(name="closesite")
async def closesite(ctx, utilisateur: discord.Member = None):
    if not in_guild(ctx):
        return
    target_site = None
    if utilisateur:
        if ctx.author.id != OWNER:
            return await ctx.send("❌ Owner uniquement pour cibler un membre.")
        target_site = D.get_site_by_user(utilisateur.id)
    else:
        target_site = D.get_site_by_channel(ctx.channel.id) or D.get_site_by_user(ctx.author.id)

    if not target_site:
        return await ctx.send("❌ Aucun site trouvé.")

    D.close_site(target_site["slug"])
    await ctx.send(f"✅ Site `/u/{target_site['slug']}` désactivé. Il affichera maintenant « Site supprimé. ».")


@bot.command(name="unclosesite")
async def unclosesite(ctx, utilisateur: discord.Member = None):
    if not in_guild(ctx):
        return
    if ctx.author.id != OWNER and not utilisateur:
        target_site = D.get_site_by_user(ctx.author.id)
    elif utilisateur:
        if ctx.author.id != OWNER:
            return await ctx.send("❌ Owner uniquement pour cibler un membre.")
        target_site = D.get_site_by_user(utilisateur.id)
    else:
        target_site = D.get_site_by_user(ctx.author.id)

    if not target_site:
        return await ctx.send("❌ Aucun site trouvé.")

    D.restore_site(target_site["slug"])
    url = f"{PUBLIC_URL}/u/{target_site['slug']}"
    await ctx.send(f"✅ Site réactivé : {url}")


@bot.command(name="help")
async def help_(ctx):
    if not in_guild(ctx):
        return
    emb = discord.Embed(
        title="📖 Commandes disponibles",
        description="Toutes les commandes du bot modo.",
        color=COLOR_GOLD,
    )
    emb.add_field(name="🌐 `+free`", value="Poste le panneau pour générer un site gratuit.", inline=False)
    emb.add_field(name="📨 `+invites [@membre]`", value="Affiche les invitations et la progression.", inline=False)
    emb.add_field(name="⏱️ `+addtime <temps> @membre`", value="Owner — ajoute du temps d'accès.", inline=False)
    emb.add_field(name="🗑️ `+close`", value="Lance la suppression du ticket (5s). `+unclose` pour annuler.", inline=False)
    emb.add_field(name="❌ `+closesite [@membre]`", value="Désactive le site (affiche « Site supprimé. »).", inline=False)
    emb.add_field(name="✅ `+unclosesite [@membre]`", value="Réactive un site désactivé.", inline=False)
    emb.add_field(name="↩️ `+unclose`", value="Annule la suppression du ticket en cours.", inline=False)
    emb.set_footer(text="Préfixe : +")
    await ctx.send(embed=emb)


@bot.event
async def on_ready():
    print("Bot modo prêt:", bot.user)
    if not tick.is_running():
        tick.start()
    # Initialise le cache des invitations pour ce serveur
    try:
        guild = bot.get_guild(GUILD)
        if guild:
            for inv in await guild.invites():
                INVITE_CACHE[inv.code] = inv.uses or 0
    except Exception as e:
        print("[invite] init erreur:", e)
