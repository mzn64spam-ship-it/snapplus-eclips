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
GUILD = int(os.getenv("ADMIN_GUILD_ID"))
ROLE_BUYER = int(os.getenv("ROLE_ADMIN_ID"))
OWNER = int(os.getenv("OWNER_ID"))

# ---------- Couleurs ----------
COLOR_GOLD = 0xFFE600
COLOR_GREEN = 0x4ADE80
COLOR_RED = 0xFF3B3B
COLOR_BLUE = 0x5865F2
COLOR_GRAY = 0x2B2D31

intents = discord.Intents.default()
bot = commands.Bot(command_prefix="!", intents=intents)


# ---------- Utilitaires ----------
def parse_duration(s: str) -> int:
    s = s.strip().lower()
    units = {"d": 86400, "j": 86400, "h": 3600, "m": 60, "s": 1}
    total = 0
    for v, u in re.findall(r"(\d+)\s*([djhms])", s):
        total += int(v) * units[u]
    return total


def fmt_counter(sec: float) -> str:
    """Gros compteur lisible."""
    sec = int(max(0, sec))
    if sec <= 0:
        return "0s"
    d, sec = divmod(sec, 86400)
    h, sec = divmod(sec, 3600)
    m, s = divmod(sec, 60)
    if d:
        return f"{d}j {h:02d}h {m:02d}m"
    if h:
        return f"{h}h {m:02d}m {s:02d}s"
    if m:
        return f"{m}m {s:02d}s"
    return f"{s}s"


def progress_bar(pct: float, n: int = 14) -> str:
    pct = max(0.0, min(1.0, pct))
    filled = int(round(pct * n))
    return "█" * filled + "░" * (n - filled)


# ---------- Vue Freeze/Unfreeze ----------
class TimeView(discord.ui.View):
    def __init__(self, user_id: int):
        super().__init__(timeout=None)
        self.user_id = user_id

    def render(self) -> discord.Embed:
        t = D.get_time(self.user_id)
        now = time.time()
        fa = int(D.get_meta("freezeall", "0") or 0)

        acc_left = max(0, t["access_end"] - now)
        fz_left = max(0, t["freeze_end"] - now)

        if fa == 1:
            status, detail, color, emoji = (
                "🔒 **Pause admin**",
                "Aucun temps ne s'écoule.",
                COLOR_GRAY, "🔒",
            )
        elif t["frozen"]:
            status, detail, color, emoji = (
                "🧊 **En freeze**",
                "L'accès est en pause.",
                COLOR_BLUE, "🧊",
            )
        elif acc_left <= 0:
            status, detail, color, emoji = (
                "⛔ **Expiré**",
                "L'accès est terminé.",
                COLOR_RED, "⛔",
            )
        else:
            status, detail, color, emoji = (
                "🟢 **Actif**",
                "L'accès est en cours.",
                COLOR_GREEN, "🟢",
            )

        ref = max(acc_left, 30 * 86400)
        pct = (acc_left / ref) if ref else 0

        emb = discord.Embed(
            title=f"{emoji} Statut de l'accès",
            description=f"{status}\n*{detail}*",
            color=color,
            timestamp=discord.utils.utcnow(),
        )
        emb.add_field(
            name="🕐 Accès restant",
            value=f"## `{fmt_counter(acc_left)}`\n{progress_bar(pct)}",
            inline=False,
        )
        emb.add_field(
            name="🧊 Freeze restant",
            value=f"`{fmt_counter(fz_left)}`" if fz_left > 0 else "—",
            inline=True,
        )
        emb.add_field(
            name="📊 État",
            value="🧊 Frozen" if t["frozen"] else ("🟢 Actif" if acc_left > 0 else "⛔ Expiré"),
            inline=True,
        )
        emb.set_footer(text=f"User ID {self.user_id}")
        return emb

    async def _perm(self, itx) -> bool:
        if itx.user.id != self.user_id and itx.user.id != OWNER:
            await itx.response.send_message("❌ Pas autorisé.", ephemeral=True)
            return False
        return True

    async def _fa_check(self, itx) -> bool:
        if int(D.get_meta("freezeall", "0") or 0) == 1:
            await itx.response.send_message("🔒 Pause admin en cours.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="🧊 Freeze", style=discord.ButtonStyle.primary)
    async def freeze(self, itx, btn):
        if not await self._perm(itx) or not await self._fa_check(itx):
            return
        t = D.get_time(self.user_id)
        if t["frozen"]:
            return await itx.response.send_message("Déjà en freeze.", ephemeral=True)
        D.set_time(self.user_id, frozen=1)
        await itx.response.send_message("🧊 Freeze activé.", ephemeral=True)
        await itx.message.edit(embed=self.render(), view=self)

    @discord.ui.button(label="▶️ Unfreeze", style=discord.ButtonStyle.success)
    async def unfreeze(self, itx, btn):
        if not await self._perm(itx) or not await self._fa_check(itx):
            return
        t = D.get_time(self.user_id)
        if not t["frozen"]:
            return await itx.response.send_message("Pas en freeze.", ephemeral=True)
        D.set_time(self.user_id, frozen=0)
        await itx.response.send_message("▶️ Unfreeze activé.", ephemeral=True)
        await itx.message.edit(embed=self.render(), view=self)

    @discord.ui.button(label="🔄 Rafraîchir", style=discord.ButtonStyle.secondary)
    async def refresh(self, itx, btn):
        await itx.response.edit_message(embed=self.render(), view=self)


# ---------- Boucle tick ----------
@tasks.loop(seconds=5)
async def tick():
    now = time.time()
    fa = int(D.get_meta("freezeall", "0") or 0)

    for guild in bot.guilds:
        role = guild.get_role(ROLE_BUYER)
        if not role:
            continue

        for t in D.all_times():
            if t["access_end"] == 0 and t["freeze_end"] == 0 and t["frozen"] == 0:
                continue

            member = guild.get_member(t["user_id"])
            if member is None:
                continue

            if fa == 1:
                if role in member.roles:
                    try:
                        await member.remove_roles(role, reason="freezeall")
                    except Exception:
                        pass
                continue

            if t["frozen"]:
                if t["freeze_end"] <= now:
                    D.set_time(member.id, frozen=0, freeze_end=0)
                    if t["access_end"] > now and role not in member.roles:
                        try:
                            await member.add_roles(role, reason="freeze terminé")
                        except Exception:
                            pass
                else:
                    if role in member.roles:
                        try:
                            await member.remove_roles(role, reason="freeze")
                        except Exception:
                            pass
                continue

            if t["access_end"] <= now:
                if role in member.roles:
                    try:
                        await member.remove_roles(role, reason="accès expiré")
                    except Exception:
                        pass
                if t["freeze_end"] != 0 or t["frozen"] != 0:
                    D.set_time(member.id, freeze_end=0, frozen=0)
                continue

            if role not in member.roles:
                try:
                    await member.add_roles(role, reason="accès actif")
                except Exception:
                    pass


# ---------- Commandes ----------
@bot.tree.command(name="addtime", description="Ajoute du temps d'accès + freeze (owner)")
@app_commands.describe(temps="ex: 1d, 5h", utilisateur="buyer")
async def addtime(itx, temps: str, utilisateur: discord.Member):
    if itx.user.id != OWNER:
        return await itx.response.send_message("❌ Owner uniquement.", ephemeral=True)
    dur = parse_duration(temps)
    if dur <= 0:
        return await itx.response.send_message("❌ Durée invalide.", ephemeral=True)

    t = D.get_time(utilisateur.id)
    now = time.time()
    new_acc = (t["access_end"] if t["access_end"] > now else now) + dur
    new_fz = (t["freeze_end"] if t["freeze_end"] > now else now) + dur
    D.set_time(utilisateur.id, access_end=new_acc, freeze_end=new_fz, frozen=0)

    role = itx.guild.get_role(ROLE_BUYER)
    if role and role not in utilisateur.roles:
        try:
            await utilisateur.add_roles(role, reason="addtime")
        except Exception:
            pass

    # Confirmation admin (ephemeral)
    emb = discord.Embed(
        title="✅ Temps ajouté",
        color=COLOR_GREEN,
        timestamp=discord.utils.utcnow(),
    )
    emb.add_field(name="👤 Buyer", value=utilisateur.mention, inline=True)
    emb.add_field(name="⏱️ Durée ajoutée", value=f"`{temps}`", inline=True)
    emb.add_field(
        name="🕐 Accès restant",
        value=f"## `{fmt_counter(new_acc - now)}`",
        inline=False,
    )
    emb.add_field(
        name="🧊 Freeze restant",
        value=f"`{fmt_counter(new_fz - now)}`",
        inline=False,
    )
    await itx.response.send_message(embed=emb, ephemeral=True)

    # DM au buyer
    v = TimeView(utilisateur.id)
    dm = discord.Embed(
        title="🎉 Accès accordé !",
        description=f"**{temps}** de Snap+ ont été ajoutés à ton compte.",
        color=COLOR_GREEN,
        timestamp=discord.utils.utcnow(),
    )
    dm.add_field(
        name="🕐 Accès restant",
        value=f"## `{fmt_counter(new_acc - now)}`",
        inline=False,
    )
    dm.add_field(
        name="🧊 Freeze restant",
        value=f"`{fmt_counter(new_fz - now)}`",
        inline=False,
    )
    try:
        await utilisateur.send(embed=dm, view=v)
    except discord.Forbidden:
        pass


@bot.tree.command(name="addfreeze", description="Ajoute du freeze uniquement (owner)")
async def addfreeze(itx, temps: str, utilisateur: discord.Member):
    if itx.user.id != OWNER:
        return await itx.response.send_message("❌ Owner uniquement.", ephemeral=True)
    dur = parse_duration(temps)
    if dur <= 0:
        return await itx.response.send_message("❌ Durée invalide.", ephemeral=True)

    t = D.get_time(utilisateur.id)
    now = time.time()
    base = t["freeze_end"] if t["freeze_end"] > now else now
    D.set_time(utilisateur.id, freeze_end=base + dur)

    emb = discord.Embed(
        title="🧊 Freeze ajouté",
        color=COLOR_BLUE,
        timestamp=discord.utils.utcnow(),
    )
    emb.add_field(name="👤 Buyer", value=utilisateur.mention, inline=True)
    emb.add_field(name="⏱️ Ajouté", value=f"`{temps}`", inline=True)
    emb.add_field(
        name="🧊 Freeze restant",
        value=f"## `{fmt_counter(base + dur - now)}`",
        inline=False,
    )
    await itx.response.send_message(embed=emb, ephemeral=True)


@bot.tree.command(name="checktime", description="Voir le temps d'un buyer")
async def checktime(itx, utilisateur: discord.Member):
    v = TimeView(utilisateur.id)
    emb = v.render()
    emb.title = f"👤 {utilisateur.display_name}"
    await itx.response.send_message(embed=emb, view=v)


@bot.tree.command(name="statut", description="Voir le statut du service")
async def statut(itx):
    s = D.get_meta("statut", "actif")
    fa = int(D.get_meta("freezeall", "0") or 0)
    emb = discord.Embed(
        title="📊 Statut du service",
        color=COLOR_GREEN if s == "actif" else COLOR_RED,
        timestamp=discord.utils.utcnow(),
    )
    emb.add_field(
        name="Service",
        value=f"{'🟢' if s == 'actif' else '🔴'} **{s}**",
        inline=True,
    )
    emb.add_field(
        name="Pause admin",
        value="🔒 **ACTIVE**" if fa == 1 else "▶️ normale",
        inline=True,
    )
    await itx.response.send_message(embed=emb)


@bot.tree.command(name="statut_change", description="Changer le statut du service (owner)")
async def statut_change(itx, nouveau: str):
    if itx.user.id != OWNER:
        return await itx.response.send_message("❌ Owner uniquement.", ephemeral=True)
    D.set_meta("statut", nouveau)
    emb = discord.Embed(
        title="✅ Statut modifié",
        description=f"Nouveau statut : **{nouveau}**",
        color=COLOR_GREEN,
        timestamp=discord.utils.utcnow(),
    )
    await itx.response.send_message(embed=emb, ephemeral=True)


@bot.tree.command(name="freezeall", description="Pause globale (owner)")
async def freezeall(itx):
    if itx.user.id != OWNER:
        return await itx.response.send_message("❌ Owner uniquement.", ephemeral=True)
    D.set_meta("freezeall", "1")
    emb = discord.Embed(
        title="🔒 FreezeAll activé",
        description="Tous les accès sont en pause.\n**Aucun temps ne s'écoule.**",
        color=COLOR_GRAY,
        timestamp=discord.utils.utcnow(),
    )
    await itx.response.send_message(embed=emb)


@bot.tree.command(name="unfreezeall", description="Fin de pause (owner)")
async def unfreezeall(itx):
    if itx.user.id != OWNER:
        return await itx.response.send_message("❌ Owner uniquement.", ephemeral=True)
    D.set_meta("freezeall", "0")
    emb = discord.Embed(
        title="▶️ UnfreezeAll",
        description="Le service reprend.\nLes temps recommencent à s'écouler.",
        color=COLOR_GREEN,
        timestamp=discord.utils.utcnow(),
    )
    await itx.response.send_message(embed=emb)


@bot.tree.command(name="help", description="Liste des commandes")
async def help_(itx):
    emb = discord.Embed(
        title="📖 Commandes disponibles",
        description="Toutes les commandes du bot modo.",
        color=COLOR_GOLD,
    )
    emb.add_field(name="⏱️ `/addtime <temps> @user`", value="Owner — ajoute accès + freeze", inline=False)
    emb.add_field(name="🧊 `/addfreeze <temps> @user`", value="Owner — ajoute freeze uniquement", inline=False)
    emb.add_field(name="🔍 `/checktime @user`", value="Voir le temps d'un buyer", inline=False)
    emb.add_field(name="📊 `/statut`", value="Statut du service", inline=False)
    emb.add_field(name="⛔ `/freezeall`", value="Owner — pause globale", inline=False)
    emb.add_field(name="▶️ `/unfreezeall`", value="Owner — fin de pause", inline=False)
    await itx.response.send_message(embed=emb)


@bot.event
async def on_ready():
    print("Bot modo prêt:", bot.user)
    guild = discord.Object(id=GUILD)
    bot.tree.copy_global_to(guild=guild)
    synced = await bot.tree.sync(guild=guild)
    print(f"Synced {len(synced)} commands to guild {GUILD}")
    if not tick.is_running():
        tick.start()


bot.run(TOKEN)
