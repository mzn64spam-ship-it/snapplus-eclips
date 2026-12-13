ProjetAlphaNum — Snap+ 1 an
Système de distribution d'accès payants avec gestion du temps (freeze / pause admin).
Architecture

Composants
Site Flask (`app.py`) : formulaire utilisateur, API `/api/start`, `/api/code`, `/api/state`
Bot admin (`bot_admin.py`) : reçoit les numéros en Discord, valide/refuse, notifie Flask via `/internal/set_state`
Bot modo (`bot_modo.py`) : gère les buyers (accès + freeze + rôle), commandes `/addtime`, `/addfreeze`, `/freezeall`, `/unfreezeall`
Base : SQLite `snapplus.db` (mode WAL pour multi-process)
Vocabulaire
Owner : toi, tous les droits
Buyer : personne qui a payé un accès temporaire (rôle + temps d'accès + temps de freeze)
Staff : modérateurs (hors système de temps)
Freeze : pause du temps d'accès (le freeze time descend à la place)
FreezeAll : pause admin globale (aucun temps ne descend, le service est "off")
Logique temps
État	Rôle buyer	`access_end`	`freeze_end`
Actif	✅ donné	descend	figé
Freeze (bouton)	❌ retiré	figé	descend
FreezeAll (admin)	❌ retiré	figé	figé
Cas B intégré : si `freeze_end` atteint 0 pendant un freeze → retour auto en accès actif.
Démarrage (local)
```bash
pip install -r requirements.txt

# Terminal 1
python app.py

# Terminal 2
python bot_admin.py

# Terminal 3
python bot_modo.py

a2559d7e7523623d08fae717e4fa4839eff64b56c1cbf305b33c0392f5aafb40215646267cdcf6dabd7e6f5d47970b2cb9780dae9df6171a0903df7d3deb24be
