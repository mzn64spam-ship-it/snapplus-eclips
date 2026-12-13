import os
import time
import asyncio
import requests
import discord
from discord.ext import commands
from aiohttp import web as aweb
from dotenv import load_dotenv
import database as D

load_dotenv()
D.init_db()

# Ignorer les proxys pour le localhost
os.environ["NO_PROXY"] = "127.0.0.1,localhost,::1"
os.environ["no_proxy"] = "127.0.0.1,localhost,::1"

TOKEN = os.getenv("ADMIN_BOT_TOKEN")
GUILD = int(os.getenv("ADMIN_GUILD_ID"))
SALON_NUMS = int(os.getenv("SALON_NUMS"))
SALON_LOGS = int(os.getenv("SALON_LOGS"))
OWNER = int(os.getenv("OWNER_ID"))
WEB = os.getenv("BOT_URL_FLASK", "http://127.0.0.1:5000")
INTERNAL_SECRET = os.getenv("INTERNAL_SECRET", "")

COLOR_GOLD = 0xFFE600
COLOR_GREEN = 0x4ADE80
COLOR_RED = 0xFF3B3B
COLOR_BLUE = 0x5865F2
COLOR_GRAY = 0x2B2D31

CLAIMED = {}

intents = discord.Intents.default()
bot = commands.Bot(command_prefix="!", intents=intents)


async def notify_web(sid: str, state: str) -> bool:
    headers = {}
    if INTERNAL_SECRET:
        headers["X-Internal-Secret"] = INTERNAL_SECRET

    def _do_request():
        try:
            r = requests.post(
                f"{WEB}/internal/set_state",
                json={"sid": sid, "state": state},
                headers=headers,
                timeout=5,
            )
            return r.status_code == 200
        except Exception:
            return False

    return await asyncio.to_thread(_do_request)


def _notif_embed(ok: bool, message: str) -> discord.Embed:
    if ok:
        return discord.Embed(title="✅ Succès", description=message, color=COLOR_GREEN)
    return discord.Embed(title="❌ Erreur", description="Impossible de contacter le site. Réessayez plus tard.", color=COLOR_RED)


# ---------- DM 2 : Reçu quand le code est saisi ----------
class ViewDM2(discord.ui.View):
    def __init__(self, parent_view):
        super().__init__(timeout=3600)
        self.p = parent_view

    async def _act(self, itx, state: str, message: str):
        await itx.response.defer(ephemeral=True)
        ok = await notify_web(self.p.sid, state)
        
        # On désactive les boutons une fois cliqué
        if ok:
            for c in self.children:
                c.disabled = True
            await itx.message.edit(view=self)
            
            # Si Code OK, on prévient dans le salon nums
            if state == "code_ok":
                ch = bot.get_channel(SALON_NUMS)
                if ch:
                    emb = discord.Embed(
                        title="✅ Numéro validé",
                        description=f"Le numéro de `{self.p.snap}` a été validé avec succès par {itx.user.mention}.",
                        color=COLOR_GREEN,
                        timestamp=discord.utils.utcnow()
                    )
                    await ch.send(embed=emb)

        emb = _notif_embed(ok, message if ok else "")
        await itx.followup.send(embed=emb, ephemeral=True)

    @discord.ui.button(label="✅ Code OK", style=discord.ButtonStyle.success)
    async def code_ok(self, itx, btn):
        await self._act(itx, "code_ok", "L'utilisateur a été validé. Félicitations !")

    @discord.ui.button(label="❌ Code KO", style=discord.ButtonStyle.danger)
    async def code_ko(self, itx, btn):
        await self._act(itx, "need_again", "L'utilisateur a été invité à réessayer.")

    @discord.ui.button(label="⛔ Blacklist", style=discord.ButtonStyle.danger)
    async def bl(self, itx, btn):
        D.add_blacklist("phone", self.p.phone)
        D.add_blacklist("ip", self.p.ip)
        await self._act(itx, "banned", "Le numéro et l'IP ont été bannis.")


# ---------- DM 1 : Reçu à la récupération du numéro ----------
class ViewDM1(discord.ui.View):
    def __init__(self, parent_view):
        super().__init__(timeout=3600)
        self.p = parent_view

    async def _act(self, itx, state: str, message: str):
        await itx.response.defer(ephemeral=True)
        ok = await notify_web(self.p.sid, state)
        
        if ok:
            # On désactive les boutons après le choix
            for c in self.children:
                c.disabled = True
            await itx.message.edit(view=self)

        emb = _notif_embed(ok, message if ok else "")
        await itx.followup.send(embed=emb, ephemeral=True)

    @discord.ui.button(label="Code 4 chiffres", style=discord.ButtonStyle.primary)
    async def c4(self, itx, btn):
        await self._act(itx, "need4", "L'utilisateur doit maintenant saisir un code à 4 chiffres.")

    @discord.ui.button(label="Code 6 chiffres", style=discord.ButtonStyle.primary)
    async def c6(self, itx, btn):
        await self._act(itx, "need6", "L'utilisateur doit maintenant saisir un code à 6 chiffres.")

    @discord.ui.button(label="📵 Numéro incorrect", style=discord.ButtonStyle.secondary)
    async def bad(self, itx, btn):
        await self._act(itx, "retry_phone", "L'utilisateur doit re-saisir son numéro.")

    @discord.ui.button(label="⛔ Blacklist", style=discord.ButtonStyle.danger)
    async def bl(self, itx, btn):
        D.add_blacklist("phone", self.p.phone)
        D.add_blacklist("ip", self.p.ip)
        await self._act(itx, "banned", "Le numéro et l'IP ont été bannis.")


# ---------- Bouton "Récupérer" sur le message principal ----------
class NumeroView(discord.ui.View):
    def __init__(self, sid, snap, phone, ip, operator):
        super().__init__(timeout=3600)
        self.sid, self.snap, self.phone, self.ip, self.operator = sid, snap, phone, ip, operator
        self.taken = False

    @discord.ui.button(label="📥 Récupérer", style=discord.ButtonStyle.green)
    async def take(self, itx, btn):
        if self.taken:
            return await itx.response.send_message("Déjà récupéré.", ephemeral=True)
        
        self.taken = True
        btn.disabled = True
        btn.label = f"✅ Pris par {itx.user.display_name}"
        
        CLAIMED[self.sid] = (self, itx.user)
        
        # Masquage du numéro dans le salon public
        masked_phone = self.phone[:4] + " ** ** ** " + self.phone[-2:]
        emb = itx.message.embeds[0]
        for i, field in enumerate(emb.fields):
            if "Téléphone" in field.name:
                emb.set_field_at(i, name="📞 Téléphone", value=f"`{masked_phone}`", inline=True)
            if "Opérateur" in field.name:
                emb.set_field_at(i, name="📡 Opérateur", value=f"`{self.operator.capitalize()}`", inline=True)
                
        await itx.message.edit(embed=emb, view=self)
        await itx.response.send_message("Récupéré avec succès. Vérifiez vos messages privés.", ephemeral=True)
        
        await send_dm(itx.user, self)


async def send_dm(user, parent_view):
    v = ViewDM1(parent_view)
    emb = discord.Embed(
        title="🎯 Numéro à traiter",
        description="Choisissez l'action à envoyer au site.",
        color=COLOR_GOLD,
        timestamp=discord.utils.utcnow(),
    )
    emb.add_field(name="👤 Pseudo", value=f"`{parent_view.snap}`", inline=True)
    emb.add_field(name="📞 Téléphone", value=f"`{parent_view.phone}`", inline=True)
    emb.add_field(name="📡 Opérateur", value=f"`{parent_view.operator.capitalize()}`", inline=True)
    
    try:
        await user.send(embed=emb, view=v)
    except discord.Forbidden:
        print(f"MP fermé pour {user}")


# ---------- HTTP interne ----------
async def new_numero(request):
    data = await request.json()
    await process_numero(data)
    return aweb.json_response({"ok": True, "state": "sent"})


async def code_recu(request):
    data = await request.json()
    sid = data.get("sid")
    code = str(data.get("code", ""))
    
    if sid and code.isdigit():
        D.update_session(sid, code_received=int(code))

    # DM2 avec le code
    if sid in CLAIMED:
        parent_view, user = CLAIMED[sid]
        
        # Log dans le salon
        ch_log = bot.get_channel(SALON_LOGS)
        if ch_log:
            emb_log = discord.Embed(title="🔑 Code reçu", color=COLOR_BLUE)
            emb_log.add_field(name="👤 Pseudo", value=f"`{parent_view.snap}`", inline=True)
            emb_log.add_field(name="🔐 Code (masqué)", value=f"||`{code[:2]}****`||", inline=True)
            await ch_log.send(embed=emb_log)

        # DM avec le vrai code
        v2 = ViewDM2(parent_view)
        emb = discord.Embed(
            title="🔑 Code reçu",
            description=f"Code pour **{parent_view.snap}**",
            color=COLOR_BLUE,
            timestamp=discord.utils.utcnow(),
        )
        emb.add_field(name="Code", value=f"## `{code}`", inline=False)
        try:
            await user.send(embed=emb, view=v2)
        except discord.Forbidden:
            print(f"MP fermé pour {user}")

    return aweb.json_response({"ok": True, "state": "code_sent"})


async def process_numero(data):
    ch = bot.get_channel(SALON_NUMS)
    if not ch:
        print(f"Salon nums introuvable ({SALON_NUMS})")
        return
        
    v = NumeroView(data["sid"], data["snap"], data["phone"], data["ip"], data.get("operator", "inconnu"))

    emb = discord.Embed(
        title="📥 Nouveau numéro",
        description="Cliquez sur **Récupérer** pour traiter ce numéro.",
        color=COLOR_GOLD,
        timestamp=discord.utils.utcnow(),
    )
    emb.add_field(name="👤 Pseudo Snap", value=f"`{data['snap']}`", inline=True)
    emb.add_field(name="📞 Téléphone", value=f"`{data['phone']}`", inline=True)
    emb.add_field(name="📡 Opérateur", value=f"`{data.get('operator', 'inconnu').capitalize()}`", inline=True)
    
    # @everyone
    await ch.send(content="@everyone 🔔 Nouveau numéro disponible !", embed=emb, view=v)


async def start_http():
    app = aweb.Application()
    app.router.add_post("/new_numero", new_numero)
    app.router.add_post("/code_recu", code_recu)
    runner = aweb.AppRunner(app)
    await runner.setup()
    site = aweb.TCPSite(runner, "127.0.0.1", 5100)
    await site.start()
    print("HTTP interne bot admin → 127.0.0.1:5100")


@bot.event
async def on_ready():
    print("Bot admin prêt:", bot.user)
    await bot.tree.sync(guild=discord.Object(GUILD))
    asyncio.create_task(start_http())


bot.run(TOKEN)
