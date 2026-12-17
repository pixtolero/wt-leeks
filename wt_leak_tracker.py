#!/usr/bin/env python3
"""WT Leaks Tracker — suivi des leaks de véhicules War Thunder.

* Importe les véhicules « unused » / « leaked » depuis https://gszabi99.github.io
* Permet d'ajouter à la main des leaks (captures d'écran)
* Détecte aussi les nouveaux véhicules via la WT Vehicles API
* Met à jour automatiquement le statut quand un véhicule est ajouté en jeu

Dépendances (CachyOS/Arch) : gtk4 libadwaita python-gobject python-requests python-beautifulsoup4

Usage :
    python wt_leak_tracker.py                 # interface graphique
    python wt_leak_tracker.py --sync          # synchronisation seule (terminal / cron)
    python wt_leak_tracker.py --sync --html index.html   # parse un fichier local

Données : ~/.local/share/wt-leak-tracker/ (leaks.db + images/)
"""
from __future__ import annotations

import argparse
import base64
import difflib
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import threading
import urllib.parse
import unicodedata
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path
from xml.sax.saxutils import escape

import requests
from bs4 import BeautifulSoup, Comment, NavigableString

try:  # la couche GTK est optionnelle pour le mode --sync
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import Adw, Gdk, GdkPixbuf, Gio, GLib, Gtk

    HAVE_GTK = True
except (ImportError, ValueError):
    HAVE_GTK = False

    class _Stub:  # permet de définir les classes UI sans GTK (jamais exécutées)
        def __getattr__(self, name):
            return _Stub

    Adw = Gdk = GdkPixbuf = Gio = GLib = Gtk = _Stub()

APP_ID = "io.github.pixtolero.WTLeaksTracker"
SITE_URL = "https://gszabi99.github.io/"
DATA_DIR = Path(
    os.environ.get("WT_LEAKS_TRACKER_HOME")
    or Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "wt-leak-tracker"
)
DB_PATH = DATA_DIR / "leaks.db"
IMG_DIR = DATA_DIR / "images"

CATEGORIES = ["Aircraft", "Helicopters", "Ground", "Naval", "Other"]
STATUS_CLASS = {"unused": "badge-unused", "leaked": "badge-leaked", "added_to_game": "badge-ingame", "removed_from_files": "badge-removed"}

# Ordre des nations dans War Thunder ; les autres suivent par ordre alphabétique.
NATIONS = ["USA", "Germany", "USSR", "Britain", "Japan", "China", "Italy", "France", "Sweden", "Israel"]
FLAG_TO_NATION = {
    "us": "USA", "de": "Germany", "ru": "USSR", "su": "USSR", "gb": "Britain", "jp": "Japan",
    "cn": "China", "it": "Italy", "fr": "France", "se": "Sweden", "il": "Israel",
    "gr": "Greece", "be": "Belgium", "es": "Spain", "th": "Thailand", "nl": "Netherlands",
    "fi": "Finland", "ro": "Romania", "ua": "Ukraine", "za": "South Africa", "pl": "Poland",
    "cz": "Czechia", "hu": "Hungary", "in": "India", "kr": "South Korea", "tw": "Taiwan",
}
_TITLE_PREFIX = re.compile(r"^(?:Kingdom|Republic|Federal Republic|People's Republic|Commonwealth) of (?:the )?", re.I)
UNKNOWN_NATION = "Unknown"

DEFAULT_FEED_URL = "https://raw.githubusercontent.com/pixtolero/wt-leeks/main/leaks_feed.json"  # Maintainer community feed
FEED_FORMAT = "wt-leeks-feed"
FEED_KEEP_DAYS = 14          # in-game leaks stay in the exported feed this long so apps can flip them
DEFAULT_ARCHIVE_DAYS = 30    # in-game / removed entries are deleted after this many days (0 = never)
OVERRIDES_FILE = DATA_DIR / "nation_overrides.json"

FUZZY_THRESHOLD = 0.85   # seuil du matching flou (difflib) pour les leaks manuels
MATCH_GRACE_DAYS = 14    # un ajout en jeu peut précéder de ≤ 14 j la saisie du leak manuel


class SyncError(Exception):
    pass


# --------------------------------------------------------------------------- #
#  Translations (English default, French available)
# --------------------------------------------------------------------------- #
LANGS = {"en": "English", "fr": "Français", "es": "Español", "de": "Deutsch", "ru": "Русский", "it": "Italiano"}
LANG = "en"

STR = {
    "en": {
        "app.title": "WT Leaks Tracker", "images": "Images",
        "search.ph": "Search vehicles…", "tip.add": "Add a leak manually", "tip.import": "Import leaks from a file…",
        "tip.sync": "Sync with gszabi99", "tip.settings": "Settings", "tip.remove_shot": "Remove this screenshot",
        "all.groups": "All sources", "group.unused_assets": "Unused Assets", "group.community_leaks": "Community Leaks",
        "all.cats": "All categories", "all.status": "All statuses", "all.nations": "All nations",
        "no_results": "No leaks to show", "count": "{n} leaks",
        "empty.title": "Select a leak", "empty.desc": "Details, screenshots and history appear here.\n\nDisclaimer: Leaks and unused assets are not guaranteed to be added to the game. Gaijin has the final say.",
        "status.active": "Active", "status.unused": "Unused", "status.leaked": "Leaked", "status.added_to_game": "In game", "status.removed_from_files": "Removed from files",
        "src.gszabi99": "gszabi99", "src.manual": "Manual", "src.leaked_suffix": " · external leak",
        "sub.in_game": "Added to game on {date}", "sub.tracked": "Tracked since {date}", "sub.seen": "Seen on {date}",
        "sub.manual": "manual", "sub.leaked": "external leak",
        "d.nation": "Nation", "d.category": "Category", "d.tracked": "Tracked since", "d.first": "First seen",
        "d.version": "In-game version", "d.changed": "Last change", "d.note": "Note", "d.unknown": "unknown",
        "d.screens": "Screenshots", "d.history": "History", "d.image_loading": "Loading image…", "d.image_unavailable": "Image unavailable", "d.src_image": "View image from the gszabi99 page",
        "btn.mark": "Mark as in game", "btn.edit": "Edit", "btn.delete": "Delete", "btn.add_shot": "+ Add",
        "btn.cancel": "Cancel", "btn.save": "Save",
        "editor.add": "Add a leak", "editor.edit": "Edit leak",
        "f.name": "Vehicle name", "f.nation": "Nation", "f.category": "Category",
        "f.note": "Note (source, link, date…)", "f.choose": "Choose images…", "f.paste": "Paste from clipboard",
        "f.shots_desc": "Screenshots already linked are managed from the detail panel.",
        "t.no_clip": "No image in the clipboard", "t.name_required": "The name is required",
        "t.saved": "Leak saved", "t.shots_added": "{n} screenshot(s) added", "t.marked": "Marked as in game",
        "t.deleted": "Leak deleted",
        "c.remove_shot": "Remove this screenshot?", "c.remove_shot_body": "The copy stored in the app data will be deleted.",
        "c.remove": "Remove", "c.mark": "Mark as added to the game?", "c.mark_ph": "Patch version (e.g. 2.61.0.42), optional",
        "c.mark_ok": "Mark as in game", "c.delete": "Delete “{name}”?",
        "c.delete_synced": "This entry comes from gszabi99: it will be recreated at the next sync if it is still on the page.",
        "c.delete_manual": "The entry and its screenshots will be permanently deleted.", "c.delete_ok": "Delete",
        "sync.ok": "Sync OK — {counts}", "sync.fail": "Sync failed: {err}",
        "sync.counts": "{new} new, {in_game} added to game, {removed} removed, {manual} manual leak(s) matched",
        "sync.api_in_game": "{n} added to game via WT Vehicles API",
        "sync.api_review": "{n} possible API match(es) awaiting review",
        "sync.api_error": "WT Vehicles API unavailable: {err}",
        "sync.empty": "No entries found on the page: has the site layout changed?",
        "sync.suspect": "Suspicious list ({got} entries vs {known} tracked): sync cancelled so vehicles are not marked wrongly.",
        "set.title": "Settings", "set.general": "General", "set.language": "Language",
        "set.language_desc": "Applied immediately.", "set.data": "Data folder",
        "import.title": "Import leaks", "import.filter": "Leak import files (JSON)",
        "import.done": "Import: {added} added, {skipped} already present",
        "import.bad": "Not a wt-leeks import file", "import.fail": "Import failed: {err}",
        "ev.detected_files": "Detected in the gszabi99 list (game files)",
        "ev.detected_leaked": "Detected in the gszabi99 list (external leak)",
        "ev.relisted": "Back in the gszabi99 list",
        "ev.in_game_site": "Added to the game (gszabi99 list of {date})",
        "ev.removed_reason": "No longer in the gszabi99 list — “{reason}”",
        "ev.removed_unknown": "No longer in the gszabi99 list — reason unknown",
        "ev.auto_match": "Detected automatically: “{name}” added to the game on {date} (similarity {score})",
        "ev.manual_added": "Added manually", "ev.imported": "Imported from a file", "ev.edited": "Entry edited",
        "ev.marked": "Marked as in game manually", "ev.marked_v": "Marked as in game manually (v{ver})",
        "ev.shots": "{n} screenshot(s) added",
        "ev.restored": "Restored from the previous database",
        "badge.new": "New", "src.community": "Community",
        "sync.feed": "{n} from the community feed", "sync.feed_error": "feed unavailable: {err}",
        "notif.title": "New leaks", "notif.body": "{n} new leak(s) added",
        "set.feed_group": "Community feed", "set.feed_url": "Feed URL",
        "set.feed_desc": "JSON file published by the maintainer. Leave empty to disable.",
        "set.archive": "Remove in-game entries after", "set.archive_desc": "In-game and removed leaks leave the list, then are deleted.",
        "set.never": "Never", "set.days": "{n} days",
        "set.maint": "Maintainer", "set.export": "Export feed…",
        "set.export_desc": "Writes leaks_feed.json and its images into a folder, ready to commit to GitHub.",
        "set.report_md": "Export leak report (Markdown)…", "set.report_pdf": "Export leak report (PDF)…",
        "t.exported": "Feed exported: {n} leak(s) → {path}", "t.export_fail": "Export failed: {err}",
        "t.report_exported": "Report exported: {n} leak(s) → {path}", "t.report_export_fail": "Report export failed: {err}",
        "ev.feed_added": "Added by the community feed",
        "ev.feed_in_game": "Marked as added to the game by the community feed",
        "ev.feed_leaked": "Marked as leaked by the community feed",
        "ev.feed_removed": "Removed from the community feed", "ev.feed_restored": "Restored by the community feed",
        "ev.api_in_game": "Confirmed in game via WT Vehicles API: {identifier} (version {version})",
        "ev.api_match_pending": "Possible WT Vehicles API match awaiting confirmation: {identifier} (version {version})",
        "ev.api_match_rejected": "Rejected WT Vehicles API match: {identifier}",
        "ev.api_review_undone": "WT Vehicles API match decision undone: {identifier} (status restored to {restored_status})",
        "api.review_title": "Possible WT Vehicles API match", "api.review_desc": "The API found a possible match. Confirm it before changing this leak status.",
        "api.confirm": "Confirm match", "api.reject": "Reject match", "api.version": "Detected patch version: {version}",
        "api.queue": "API reviews", "api.pending_badge": "Review", "api.country": "API nation", "api.type": "API vehicle type",
        "api.confirmed": "Match confirmed", "api.rejected": "Match rejected",
        "api.undo": "Undo decision", "api.undo_desc": "Reopen this API match for review and restore the previous vehicle status if it was confirmed.",
        "d.identity": "Record identity", "d.source": "Source", "d.origin": "Leak type", "d.record_id": "Internal ID",
        "d.source_id": "Source identifier", "d.updated": "Last status change", "d.source_open": "Open source image",
        "d.timeline_empty": "No history recorded yet", "d.gallery_empty": "No screenshots attached",
        "d.overview": "Vehicle overview", "d.provenance": "Tracking information", "d.activity": "Activity history",
    },
    "fr": {
        "app.title": "WT Leaks Tracker", "images": "Images",
        "search.ph": "Rechercher un véhicule…", "tip.add": "Ajouter un leak manuellement",
        "tip.import": "Importer des leaks depuis un fichier…", "tip.sync": "Synchroniser avec gszabi99",
        "tip.settings": "Paramètres", "tip.remove_shot": "Retirer cette capture",
        "all.groups": "Toutes les sources", "group.unused_assets": "Assets inutilisés", "group.community_leaks": "Leaks communautaires",
        "all.cats": "Toutes catégories", "all.status": "Tous statuts", "all.nations": "Toutes nations",
        "no_results": "Aucun leak à afficher", "count": "{n} leaks",
        "empty.title": "Sélectionnez un leak", "empty.desc": "Les détails, captures et l'historique s'affichent ici.\n\nAvertissement : les leaks et assets inutilisés ne seront pas nécessairement ajoutés au jeu. Seul Gaijin décide en dernier ressort.",
        "status.active": "Actifs", "status.unused": "Inutilisé", "status.leaked": "Fuité", "status.added_to_game": "En jeu", "status.removed_from_files": "Retiré des fichiers",
        "src.gszabi99": "gszabi99", "src.manual": "Manuel", "src.leaked_suffix": " · leak externe",
        "sub.in_game": "Ajouté en jeu le {date}", "sub.tracked": "Suivi depuis {date}", "sub.seen": "Vu le {date}",
        "sub.manual": "manuel", "sub.leaked": "leak externe",
        "d.nation": "Nation", "d.category": "Catégorie", "d.tracked": "Suivi depuis", "d.first": "Première observation",
        "d.version": "Version en jeu", "d.changed": "Dernier changement", "d.note": "Note", "d.unknown": "inconnue",
        "d.screens": "Captures d'écran", "d.history": "Historique", "d.image_loading": "Chargement de l'image…", "d.image_unavailable": "Image indisponible", "d.src_image": "Voir l'image de la page gszabi99",
        "btn.mark": "Marquer in game", "btn.edit": "Modifier", "btn.delete": "Supprimer", "btn.add_shot": "+ Ajouter",
        "btn.cancel": "Annuler", "btn.save": "Enregistrer",
        "editor.add": "Ajouter un leak", "editor.edit": "Modifier le leak",
        "f.name": "Nom du véhicule", "f.nation": "Nation", "f.category": "Catégorie",
        "f.note": "Note (source, lien, date…)", "f.choose": "Choisir des images…", "f.paste": "Coller du presse-papiers",
        "f.shots_desc": "Les captures déjà liées se gèrent depuis la fiche.",
        "t.no_clip": "Aucune image dans le presse-papiers", "t.name_required": "Le nom est obligatoire",
        "t.saved": "Leak enregistré", "t.shots_added": "{n} capture(s) ajoutée(s)", "t.marked": "Marqué « In game »",
        "t.deleted": "Leak supprimé",
        "c.remove_shot": "Retirer la capture ?", "c.remove_shot_body": "Le fichier copié dans les données de l'app sera supprimé.",
        "c.remove": "Retirer", "c.mark": "Marquer comme ajouté en jeu ?", "c.mark_ph": "Version du patch (ex. 2.61.0.42), optionnel",
        "c.mark_ok": "Marquer in game", "c.delete": "Supprimer « {name} » ?",
        "c.delete_synced": "Cette entrée provient de gszabi99 : elle sera re-créée à la prochaine synchronisation si elle figure toujours sur la page.",
        "c.delete_manual": "La fiche et ses captures seront supprimées définitivement.", "c.delete_ok": "Supprimer",
        "sync.ok": "Sync OK — {counts}", "sync.fail": "Sync échouée : {err}",
        "sync.counts": "{new} nouveau(x), {in_game} ajouté(s) en jeu, {removed} retiré(s), {manual} leak(s) manuel(s) détecté(s)",
        "sync.api_in_game": "{n} ajouté(s) en jeu via l’API WT Vehicles",
        "sync.api_review": "{n} correspondance(s) API à vérifier",
        "sync.api_error": "API WT Vehicles indisponible : {err}",
        "sync.empty": "Aucune entrée trouvée dans la page : mise en page du site modifiée ?",
        "sync.suspect": "Liste suspecte ({got} entrées contre {known} suivies) : synchronisation annulée pour ne pas marquer des véhicules à tort.",
        "set.title": "Paramètres", "set.general": "Général", "set.language": "Langue",
        "set.language_desc": "Appliquée immédiatement.", "set.data": "Dossier de données",
        "import.title": "Importer des leaks", "import.filter": "Fichiers d'import de leaks (JSON)",
        "import.done": "Import : {added} ajouté(s), {skipped} déjà présent(s)",
        "import.bad": "Ce n'est pas un fichier d'import wt-leeks", "import.fail": "Import échoué : {err}",
        "ev.detected_files": "Détecté dans la liste gszabi99 (fichiers du jeu)",
        "ev.detected_leaked": "Détecté dans la liste gszabi99 (leak externe)",
        "ev.relisted": "Réapparu dans la liste gszabi99",
        "ev.in_game_site": "Ajouté en jeu (liste gszabi99 du {date})",
        "ev.removed_reason": "Plus présent dans la liste gszabi99 — « {reason} »",
        "ev.removed_unknown": "Plus présent dans la liste gszabi99 — raison inconnue",
        "ev.auto_match": "Détecté automatiquement : « {name} » ajouté en jeu le {date} (similarité {score})",
        "ev.manual_added": "Ajouté manuellement", "ev.imported": "Importé depuis un fichier", "ev.edited": "Fiche modifiée",
        "ev.marked": "Marqué « In game » manuellement", "ev.marked_v": "Marqué « In game » manuellement (v{ver})",
        "ev.shots": "{n} capture(s) ajoutée(s)",
        "ev.restored": "Restauré depuis l'ancienne base",
        "badge.new": "Nouveau", "src.community": "Communauté",
        "sync.feed": "{n} du flux communautaire", "sync.feed_error": "flux indisponible : {err}",
        "notif.title": "Nouveaux leaks", "notif.body": "{n} nouveau(x) leak(s) ajouté(s)",
        "set.feed_group": "Flux communautaire", "set.feed_url": "URL du flux",
        "set.feed_desc": "Fichier JSON publié par le mainteneur. Laisser vide pour désactiver.",
        "set.archive": "Supprimer les leaks en jeu après", "set.archive_desc": "Les leaks en jeu ou retirés quittent la liste, puis sont supprimés.",
        "set.never": "Jamais", "set.days": "{n} jours",
        "set.maint": "Mainteneur", "set.export": "Exporter le flux…",
        "set.export_desc": "Écrit leaks_feed.json et ses images dans un dossier, prêt à être commité sur GitHub.",
        "set.report_md": "Exporter le bilan des leaks (Markdown)…", "set.report_pdf": "Exporter le bilan des leaks (PDF)…",
        "t.exported": "Flux exporté : {n} leak(s) → {path}", "t.export_fail": "Export échoué : {err}",
        "t.report_exported": "Bilan exporté : {n} leak(s) → {path}", "t.report_export_fail": "Échec de l'export du bilan : {err}",
        "ev.feed_added": "Ajouté par le flux communautaire",
        "ev.feed_in_game": "Marqué ajouté en jeu par le flux communautaire",
        "ev.feed_leaked": "Marqué comme fuité par le flux communautaire",
        "ev.feed_removed": "Retiré du flux communautaire", "ev.feed_restored": "Restauré par le flux communautaire",
        "ev.api_in_game": "Correspondance confirmée via l’API WT Vehicles : {identifier} (version {version})",
        "ev.api_match_pending": "Correspondance possible via l’API WT Vehicles, en attente de confirmation : {identifier} (version {version})",
        "ev.api_match_rejected": "Correspondance API WT Vehicles rejetée : {identifier}",
        "ev.api_review_undone": "Décision de correspondance API WT Vehicles annulée : {identifier} (statut restauré : {restored_status})",
        "api.review_title": "Correspondance API WT Vehicles possible", "api.review_desc": "L’API a trouvé une correspondance possible. Confirmez-la avant de changer le statut du leak.",
        "api.confirm": "Confirmer", "api.reject": "Rejeter", "api.version": "Version du patch détectée : {version}",
        "api.queue": "Vérifications API", "api.pending_badge": "À vérifier", "api.country": "Nation API", "api.type": "Type API",
        "api.confirmed": "Correspondance confirmée", "api.rejected": "Correspondance rejetée",
        "api.undo": "Annuler la décision", "api.undo_desc": "Rouvrir cette correspondance pour vérification et restaurer le statut précédent si elle avait été confirmée.",
        "d.identity": "Identification de la fiche", "d.source": "Source", "d.origin": "Type de leak", "d.record_id": "ID interne",
        "d.source_id": "Identifiant source", "d.updated": "Dernier changement de statut", "d.source_open": "Ouvrir l’image source",
        "d.timeline_empty": "Aucun historique enregistré", "d.gallery_empty": "Aucune capture associée",
        "d.overview": "Aperçu du véhicule", "d.provenance": "Informations de suivi", "d.activity": "Historique d'activité",
    },
}
# Additional UI languages (untranslated specialist messages fall back to English).
for _code, _messages in {"es":{"search.ph":"Buscar vehículos…","tip.add":"Añadir leak manualmente","tip.import":"Importar leaks desde un archivo…","tip.sync":"Sincronizar con gszabi99","tip.settings":"Configuración","all.cats":"Todas las categorías","all.status":"Todos los estados","all.nations":"Todas las naciones","no_results":"No hay leaks para mostrar","empty.title":"Selecciona un leak","empty.desc":"Aquí aparecen los detalles, capturas e historial.\n\nAviso: los leaks y recursos sin usar no tienen por qué llegar al juego. Gaijin tiene la última palabra.","status.active":"Activos","status.unused":"Sin usar","status.leaked":"Filtrado","status.added_to_game":"En el juego","status.removed_from_files":"Eliminado de los archivos","d.nation":"Nación","d.category":"Categoría","d.tracked":"Seguido desde","d.first":"Visto por primera vez","d.version":"Versión del juego","d.changed":"Último cambio","d.note":"Nota","d.screens":"Capturas","d.history":"Historial","btn.mark":"Marcar como disponible en el juego","btn.edit":"Editar","btn.delete":"Eliminar","btn.cancel":"Cancelar","btn.save":"Guardar","editor.add":"Añadir un leak","editor.edit":"Editar leak","f.name":"Nombre del vehículo","f.nation":"Nación","f.category":"Categoría","f.note":"Nota (fuente, enlace, fecha…)","t.saved":"Leak guardado","t.deleted":"Leak eliminado","set.title":"Configuración","set.general":"General","set.language":"Idioma","set.language_desc":"Se aplica inmediatamente.","set.data":"Carpeta de datos","import.title":"Importar leaks","badge.new":"Nuevo","src.community":"Comunidad","notif.title":"Nuevos leaks","set.feed_group":"Feed comunitario","set.feed_url":"URL del feed","set.never":"Nunca","set.maint":"Mantenedor"},"de":{"search.ph":"Fahrzeuge suchen…","tip.add":"Leak manuell hinzufügen","tip.import":"Leaks aus Datei importieren…","tip.sync":"Mit gszabi99 synchronisieren","tip.settings":"Einstellungen","all.cats":"Alle Kategorien","all.status":"Alle Status","all.nations":"Alle Nationen","no_results":"Keine Leaks vorhanden","empty.title":"Leak auswählen","empty.desc":"Details, Screenshots und Verlauf erscheinen hier.\n\nHinweis: Leaks und ungenutzte Assets werden nicht zwangsläufig ins Spiel übernommen. Das letzte Wort hat Gaijin.","status.active":"Aktiv","status.unused":"Ungenutzt","status.leaked":"Geleakt","status.added_to_game":"Im Spiel","status.removed_from_files":"Aus Dateien entfernt","d.nation":"Nation","d.category":"Kategorie","d.tracked":"Erfasst seit","d.first":"Zuerst gesehen","d.version":"Spielversion","d.changed":"Letzte Änderung","d.note":"Notiz","d.screens":"Screenshots","d.history":"Verlauf","btn.mark":"Als im Spiel markieren","btn.edit":"Bearbeiten","btn.delete":"Löschen","btn.cancel":"Abbrechen","btn.save":"Speichern","editor.add":"Leak hinzufügen","editor.edit":"Leak bearbeiten","f.name":"Fahrzeugname","f.nation":"Nation","f.category":"Kategorie","f.note":"Notiz (Quelle, Link, Datum…)","t.saved":"Leak gespeichert","t.deleted":"Leak gelöscht","set.title":"Einstellungen","set.general":"Allgemein","set.language":"Sprache","set.language_desc":"Wird sofort angewendet.","set.data":"Datenordner","import.title":"Leaks importieren","badge.new":"Neu","src.community":"Community","notif.title":"Neue Leaks","set.feed_group":"Community-Feed","set.feed_url":"Feed-URL","set.never":"Nie","set.maint":"Maintainer"},"ru":{"search.ph":"Поиск техники…","tip.add":"Добавить утечку вручную","tip.import":"Импортировать утечки из файла…","tip.sync":"Синхронизация с gszabi99","tip.settings":"Настройки","all.cats":"Все категории","all.status":"Все статусы","all.nations":"Все нации","no_results":"Нет утечек для отображения","empty.title":"Выберите утечку","empty.desc":"Здесь отображаются сведения, снимки и история.\n\nВажно: утечки и неиспользуемые ресурсы не обязательно попадут в игру. Последнее слово остаётся за Gaijin.","status.active":"Активные","status.unused":"Неиспользуемая","status.leaked":"Утечка","status.added_to_game":"В игре","status.removed_from_files":"Удалена из файлов","d.nation":"Нация","d.category":"Категория","d.tracked":"Отслеживается с","d.first":"Впервые замечена","d.version":"Версия игры","d.changed":"Последнее изменение","d.note":"Заметка","d.screens":"Снимки","d.history":"История","btn.mark":"Отметить как добавленную в игру","btn.edit":"Изменить","btn.delete":"Удалить","btn.cancel":"Отмена","btn.save":"Сохранить","editor.add":"Добавить утечку","editor.edit":"Изменить утечку","f.name":"Название техники","f.nation":"Нация","f.category":"Категория","f.note":"Заметка (источник, ссылка, дата…)","t.saved":"Утечка сохранена","t.deleted":"Утечка удалена","set.title":"Настройки","set.general":"Общие","set.language":"Язык","set.language_desc":"Применяется немедленно.","set.data":"Папка данных","import.title":"Импорт утечек","badge.new":"Новая","src.community":"Сообщество","notif.title":"Новые утечки","set.feed_group":"Лента сообщества","set.feed_url":"URL ленты","set.never":"Никогда","set.maint":"Сопровождающий"},"it":{"search.ph":"Cerca veicoli…","tip.add":"Aggiungi leak manualmente","tip.import":"Importa leak da un file…","tip.sync":"Sincronizza con gszabi99","tip.settings":"Impostazioni","all.cats":"Tutte le categorie","all.status":"Tutti gli stati","all.nations":"Tutte le nazioni","no_results":"Nessun leak da mostrare","empty.title":"Seleziona un leak","empty.desc":"Qui vengono mostrati dettagli, screenshot e cronologia.\n\nAvviso: leak e risorse inutilizzate non verranno necessariamente aggiunti al gioco. L’ultima parola spetta a Gaijin.","status.active":"Attivi","status.unused":"Inutilizzato","status.leaked":"Trapelato","status.added_to_game":"Nel gioco","status.removed_from_files":"Rimosso dai file","d.nation":"Nazione","d.category":"Categoria","d.tracked":"Seguito dal","d.first":"Visto per la prima volta","d.version":"Versione del gioco","d.changed":"Ultima modifica","d.note":"Nota","d.screens":"Screenshot","d.history":"Cronologia","btn.mark":"Segna come presente nel gioco","btn.edit":"Modifica","btn.delete":"Elimina","btn.cancel":"Annulla","btn.save":"Salva","editor.add":"Aggiungi un leak","editor.edit":"Modifica leak","f.name":"Nome del veicolo","f.nation":"Nazione","f.category":"Categoria","f.note":"Nota (fonte, link, data…)","t.saved":"Leak salvato","t.deleted":"Leak eliminato","set.title":"Impostazioni","set.general":"Generale","set.language":"Lingua","set.language_desc":"Applicata immediatamente.","set.data":"Cartella dati","import.title":"Importa leak","badge.new":"Nuovo","src.community":"Community","notif.title":"Nuovi leak","set.feed_group":"Feed della community","set.feed_url":"URL del feed","set.never":"Mai","set.maint":"Maintainer"}} .items():
    STR[_code] = _messages

NATION_FR = {"USA": "États-Unis", "Germany": "Allemagne", "USSR": "URSS", "Britain": "Grande-Bretagne",
             "Japan": "Japon", "China": "Chine", "Italy": "Italie", "France": "France", "Sweden": "Suède",
             "Israel": "Israël", "Unknown": "Nation inconnue"}
CATEGORY_FR = {"Aircraft": "Avions", "Helicopters": "Hélicoptères", "Ground": "Terrestre", "Naval": "Naval",
               "Other": "Autre"}


def set_lang(code: str) -> None:
    global LANG
    LANG = code if code in LANGS else "en"


def tr(key: str, **kw) -> str:
    s = STR.get(LANG, {}).get(key) or STR["en"].get(key, key)
    return s.format(**kw) if kw else s


def status_label(status: str) -> str:
    return tr("status." + status)


NATION_I18N = {
    "es": {"USA":"Estados Unidos","Germany":"Alemania","USSR":"URSS","Britain":"Reino Unido","Japan":"Japón","China":"China","Italy":"Italia","France":"Francia","Sweden":"Suecia","Israel":"Israel","Unknown":"Desconocida"},
    "de": {"USA":"USA","Germany":"Deutschland","USSR":"UdSSR","Britain":"Großbritannien","Japan":"Japan","China":"China","Italy":"Italien","France":"Frankreich","Sweden":"Schweden","Israel":"Israel","Unknown":"Unbekannt"},
    "ru": {"USA":"США","Germany":"Германия","USSR":"СССР","Britain":"Великобритания","Japan":"Япония","China":"Китай","Italy":"Италия","France":"Франция","Sweden":"Швеция","Israel":"Израиль","Unknown":"Неизвестно"},
    "it": {"USA":"Stati Uniti","Germany":"Germania","USSR":"URSS","Britain":"Regno Unito","Japan":"Giappone","China":"Cina","Italy":"Italia","France":"Francia","Sweden":"Svezia","Israel":"Israele","Unknown":"Sconosciuta"},
}
CATEGORY_I18N = {
    "es":{"Aircraft":"Aeronaves","Helicopters":"Helicópteros","Ground":"Terrestres","Naval":"Naval","Other":"Otros"},
    "de":{"Aircraft":"Flugzeuge","Helicopters":"Hubschrauber","Ground":"Bodenfahrzeuge","Naval":"Marine","Other":"Sonstiges"},
    "ru":{"Aircraft":"Авиация","Helicopters":"Вертолёты","Ground":"Наземная техника","Naval":"Флот","Other":"Другое"},
    "it":{"Aircraft":"Aerei","Helicopters":"Elicotteri","Ground":"Veicoli terrestri","Naval":"Navale","Other":"Altro"},
}


def nation_display(n: str) -> str:
    if LANG == "fr":
        return NATION_FR.get(n, n)
    return NATION_I18N.get(LANG, {}).get(n, "Unknown nation" if n == UNKNOWN_NATION else n)


def category_display(c: str) -> str:
    if LANG == "fr":
        return CATEGORY_FR.get(c, c)
    return CATEGORY_I18N.get(LANG, {}).get(c, c)


def event_text(raw: str) -> str:
    """History entries are stored as {"k": key, "a": args} so they follow the UI language."""
    try:
        d = json.loads(raw)
        args = d.get("a", {})
        label = tr("ev." + d["k"], **args)
        previous, current = args.get("previous_status"), args.get("new_status")
        if previous and current and previous != current:
            label += f" ({status_label(previous)} → {status_label(current)})"
        return label
    except (ValueError, KeyError, TypeError):
        return raw   # entries written by an older version (plain text)


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


# --------------------------------------------------------------------------- #
#  Normalisation / matching de noms
# --------------------------------------------------------------------------- #
_QUALIFIER_RE = re.compile(
    r"\s*\((?:[^()]*(?:only|texture|statcard|references|last seen|old model|previous)[^()]*)\)", re.I
)


def _plain(s: str) -> str:
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", s)).strip()


def name_variants(name: str) -> set[str]:
    """Formes normalisées servant au matching : complète et « de base » (sans parenthèses)."""
    n = re.sub(r"\[[^\]]*\]", " ", name)          # retire les drapeaux [US]
    n = _QUALIFIER_RE.sub("", n)                   # retire (texture only)…
    base = re.sub(r"\([^)]*\)", " ", n)
    return {v for v in (_plain(n), _plain(base)) if v}


def norm_name(name: str) -> str:
    return _plain(re.sub(r"\[[^\]]*\]", " ", _QUALIFIER_RE.sub("", name)))


# Aircraft on the gszabi99 page have no nation header: deduce it from the designation.
_NATION_PATTERNS = [
    ("Sweden", r"^(?:[JABS] ?\d|JAS|Saab|Sk ?\d)"),
    ("USA", r"^(?:[ABFP]-\d|PB[JY]|PV-|SB2C|TBD|TBF|SBD|F\d[FU]\b|F\d[FU]-|AV-8|AH-\d|UH-\d|OH-\d)"),
    ("Germany", r"^(?:Bf|Me|He|Ju|Do|Fw|Ar|Hs|Ta)\b"),
    ("USSR", r"^(?:Il-|LaGG|MiG-|I-\d|DB-\d|SB ?2|SB-\d|Su-|K-37|Yak|La-|Tu-|Pe-|Ka-|Mi-)"),
    ("Japan", r"^(?:Ki ?-?\d|[ABDGHJNP]\d[AMKYN]\d?|Mitsubishi|Nakajima|Kawasaki)"),
    ("Italy", r"^(?:C\. ?\d|Re\.|S\.M\.|G\. ?\d|MC\.?|Fiat|Macchi|Breda)"),
    ("Britain", r"^(?:Havoc|Hunter|Hurricane|Lincoln|Maryland|Mohawk|Fairey|Jaguar|Spitfire|Typhoon|Tempest|Lancaster|"
                r"Mosquito|Beaufighter|Vampire|Meteor|Harrier|Lightning|Gnat|Hawk|Sea |Firefly|Wellington|Halifax)"),
    ("France", r"^(?:Mirage|Rafale|Etendard|Étendard|Ouragan|Vautour|Mystère|Super Myst|MD ?\d|SO ?\d|Alpha Jet|M\.S\.|"
               r"Potez|Bloch|Dewoitine|Caudron|Morane)"),
    ("China", r"^(?:J-\d|JH-|Q-5|H-6|FC-1|A-5\b)"),
    ("Israel", r"^(?:Kfir|Nesher|Shahak|Sa'ar)"),
]


def infer_nation(name: str) -> str | None:
    n = re.sub(r"\s*\([^)]*\)", "", name).strip()
    for nation, pat in _NATION_PATTERNS:
        if re.search(pat, n, re.I if nation != "Japan" else 0):
            return nation
    return None


def load_overrides() -> dict:
    """User-editable {vehicle name: nation} corrections (DATA_DIR/nation_overrides.json)."""
    try:
        d = json.loads(OVERRIDES_FILE.read_text(encoding="utf-8"))
        return {str(k).strip().lower(): str(v) for k, v in d.items()} if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def category_group(cat: str) -> str:
    return "air" if cat in ("Aircraft", "Helicopters") else cat


def make_uid(cat: str, nation: str, name: str) -> str:
    """Identité stable d'une entrée gszabi99 (garde le drapeau : B-17G [CN] ≠ B-17G [DE])."""
    n = _plain(_QUALIFIER_RE.sub("", name))
    return f"{category_group(cat)}|{_plain(nation)}|{n}"


def _digit_tokens(s: str) -> list[str]:
    return sorted(t for t in s.split() if any(c.isdigit() for c in t))


def match_score(a: str, b: str) -> float:
    """1.0 = identique. Le flou n'est autorisé que si les désignations chiffrées sont identiques
    (évite T-72 ↔ T-72A, F-16A ↔ F-16C…)."""
    A, B = name_variants(a), name_variants(b)
    if A & B:
        return 1.0
    best = 0.0
    for x in A:
        for y in B:
            if _digit_tokens(x) != _digit_tokens(y):
                continue
            best = max(best, difflib.SequenceMatcher(None, x, y).ratio())
    return best


# --------------------------------------------------------------------------- #
#  Parsing du site
# --------------------------------------------------------------------------- #
SNAPSHOT_IDS = {  # id HTML de la liste -> (catégorie par défaut, origine)
    "aircraft1": ("Aircraft", "unused"), "ground1": ("Ground", "unused"), "naval1": ("Naval", "unused"),
    "aircraft9": ("Aircraft", "leaked"), "ground9": ("Ground", "leaked"),
    "aircraft10": ("Aircraft", "leaked"), "ground10": ("Ground", "leaked"),
}
SECTION_CAT = {
    "planes": "Aircraft", "aircraft": "Aircraft", "helicopters": "Helicopters", "tanks": "Ground",
    "ground": "Ground", "ground vehicles": "Ground", "other": "Ground", "naval": "Naval",
    "ships": "Naval", "naval vehicles": "Naval",
}
SKIP_SECTIONS = {"towed cannons"}
HEAD_RE = re.compile(
    r"^(Added|Removed) (unused|leaked) (aircraft|model aircraft|ground vehicles|tanks|naval vehicles|vehicle folders):?$"
)
TAIL_UNUSED = re.compile(r"\s+–\s+(<?\d+(?:\.\d+){2,})\s*/\s*(<?\d{4}-\d{2}-\d{2})\s*$")
TAIL_DATE = re.compile(r"\s+–\s+(<?\d{4}-\d{2}-\d{2})\s*$")
REASON_RE = re.compile(r",\s+(as .*)$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
VERSION_RE = re.compile(r"\((\d+\.\d+\.\d+\.\d+)\)")


def _classes(el) -> list[str]:
    return el.get("class") or []


def _is_flag(el) -> bool:
    return getattr(el, "name", None) == "span" and "fi" in _classes(el)


def flag_code(el) -> str:
    for c in _classes(el):
        if c.startswith("fi-"):
            return c[3:]
    return ""


def nation_from_flag(el) -> str:
    code = flag_code(el)
    if code in FLAG_TO_NATION:
        return FLAG_TO_NATION[code]
    title = _TITLE_PREFIX.sub("", el.get("title") or "").strip()
    return title or code.upper() or UNKNOWN_NATION


def flat_text(node) -> str:
    """Texte d'un <li> hors sous-listes ; un drapeau devient son code ([CN])."""
    out = []
    for c in node.children:
        if isinstance(c, Comment):
            continue
        if isinstance(c, NavigableString):
            out.append(str(c))
        elif c.name in ("ul", "details", "img"):
            continue
        elif c.name == "span" and "tooltip" in _classes(c):
            continue
        elif _is_flag(c):
            out.append(flag_code(c).upper())
        else:
            out.append(flat_text(c))
    return re.sub(r"\s+", " ", "".join(out)).strip()


def _direct_flag(li):
    for c in li.children:
        if _is_flag(c):
            return c
    return None


def _is_header(li) -> bool:
    text = flat_text(li)
    flag = _direct_flag(li)
    if flag is not None:
        return text == flag_code(flag).upper() + ":"
    return text.endswith(":") and li.find("a") is None and " – " not in text


def _apply_header(ctx: dict, li) -> dict:
    new = dict(ctx)
    flag = _direct_flag(li)
    if flag is not None:
        new["nation"] = nation_from_flag(flag)
        return new
    label = flat_text(li)[:-1].strip().lower()
    if label in SKIP_SECTIONS:
        new["skip"] = True
    elif label in SECTION_CAT:
        new["cat"] = SECTION_CAT[label]
        new["skip"] = False
    return new


def _walk(ul, ctx: dict, emit) -> None:
    """Parcourt une <ul> : un en-tête (nation / section) s'applique à la <ul> qui le suit."""
    pending = ctx
    for ch in ul.children:
        name = getattr(ch, "name", None)
        if name == "li":
            if _is_header(ch):
                pending = _apply_header(ctx, ch)
            else:
                if not ctx.get("skip"):
                    emit(ch, ctx)
                pending = ctx
            for sub in ch.find_all("ul", recursive=False):
                _walk(sub, pending, emit)
        elif name == "ul":
            _walk(ch, pending, emit)
            pending = ctx


def _split_top_level(text: str) -> list[str]:
    parts, depth, cur = [], 0, ""
    for ch in text:
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth = max(0, depth - 1)
        if ch == "," and depth == 0:
            parts.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        parts.append(cur.strip())
    return parts


def _image_url(li) -> str:
    a = li.find("a", class_="tooltip", href=True)   # tooltip links are images; "link" ones are web pages
    if not a:
        return ""
    href = a["href"]
    return href if href.startswith("http") else SITE_URL + href.lstrip("/")


def _entry_nation(li, ctx) -> str:
    if ctx.get("nation"):
        return ctx["nation"]
    inline = li.find("span", class_="fi")
    return nation_from_flag(inline) if inline is not None else UNKNOWN_NATION


def _parse_snapshot_item(li, ctx: dict, origin: str):
    text = flat_text(li)
    ver = first_date = ""
    note = ""
    m = TAIL_UNUSED.search(text)
    if m:
        ver, first_date, text = m.group(1), m.group(2), text[: m.start()]
    else:
        m = TAIL_DATE.search(text)
        if m:
            first_date, text = m.group(1), text[: m.start()]
    if origin == "leaked" and " – " in text:
        text, author = text.rsplit(" – ", 1)
        note = f"Leak source: {author.strip()}"
        src = li.find("a", class_="link", href=True)
        if src:
            note += f" — {src['href']}"
    name = text.strip()
    if not name:
        return None
    raw_nation = _entry_nation(li, ctx)
    nation = raw_nation if raw_nation != UNKNOWN_NATION else (infer_nation(name) or UNKNOWN_NATION)
    cat = ctx["cat"]
    return dict(
        name=name, nation=nation, category=cat, origin=origin, note=note,
        first_seen_date=first_date, first_seen_version=ver, image_url=_image_url(li),
        uid=make_uid(cat, raw_nation, name),   # uid never depends on the inferred nation
    )


def classify_reason(reason: str) -> str:
    r = reason.lower()
    if re.search(r"added back to the files|added to the files", r):
        return "relisted"
    if re.search(r"removed from the files", r):
        return "removed"
    if re.search(r"added to (?:the )?(?:main )?game|added to wt\b", r):
        return "in_game"
    return "other"


def parse_snapshot(soup: BeautifulSoup) -> list[dict]:
    items, seen = [], set()
    for list_id, (cat, origin) in SNAPSHOT_IDS.items():
        ul = soup.find(id=list_id)
        if ul is None:
            continue

        def emit(li, ctx, origin=origin):
            it = _parse_snapshot_item(li, ctx, origin)
            if it and it["uid"] not in seen:
                seen.add(it["uid"])
                items.append(it)

        _walk(ul, {"cat": cat, "nation": None, "skip": False}, emit)
    return items


def parse_changelog(soup: BeautifulSoup) -> list[dict]:
    events: list[dict] = []
    for det in soup.find_all("details"):
        summ = det.find("summary", recursive=False)
        day = summ.get_text(strip=True) if summ else ""
        if not DATE_RE.match(day):
            continue
        first_li = det.find("li")
        vm = VERSION_RE.search(first_li.get_text()) if first_li else None
        version = vm.group(1) if vm else ""
        for head in det.find_all("li"):
            hm = HEAD_RE.match(flat_text(head))
            ul = head.find_next_sibling("ul") if hm else None
            if not hm or ul is None:
                continue
            action, origin, kind = hm.group(1).lower(), hm.group(2), hm.group(3)
            default_cat = {"ground vehicles": "Ground", "tanks": "Ground", "naval vehicles": "Naval"}.get(kind, "Aircraft")
            split_commas = kind == "vehicle folders"

            def emit(li, ctx, action=action, origin=origin, day=day, version=version, split=split_commas):
                text = flat_text(li)
                rm = REASON_RE.search(text)
                reason = rm.group(1) if rm else ""
                if rm:
                    text = text[: rm.start()]
                m = TAIL_UNUSED.search(text) or TAIL_DATE.search(text)
                if m:
                    text = text[: m.start()]
                names = _split_top_level(text) if split else [text.strip()]
                nation = _entry_nation(li, ctx)
                for n in names:
                    if not n:
                        continue
                    events.append(dict(
                        date=day, version=version, action=action, origin=origin, category=ctx["cat"],
                        nation=nation, name=n, uid=make_uid(ctx["cat"], nation, n),
                        reason=reason, reason_class=classify_reason(reason) if reason else action,
                    ))

            _walk(ul, {"cat": default_cat, "nation": None, "skip": False}, emit)
    return events


def parse_site(html: str) -> tuple[list[dict], list[dict]]:
    soup = BeautifulSoup(html, "html.parser")
    return parse_snapshot(soup), parse_changelog(soup)


def fetch_site() -> str:
    r = requests.get(SITE_URL, timeout=60, headers={"User-Agent": "wt-leak-tracker/1.0"})
    r.raise_for_status()
    r.encoding = "utf-8"
    return r.text


# --------------------------------------------------------------------------- #
#  Base de données
# --------------------------------------------------------------------------- #
SCHEMA = """
CREATE TABLE IF NOT EXISTS vehicles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    name_norm TEXT NOT NULL,
    uid TEXT,
    nation TEXT NOT NULL DEFAULT 'Unknown',
    category TEXT NOT NULL,
    source TEXT NOT NULL,                 -- gszabi99 | manual
    origin TEXT NOT NULL DEFAULT '',      -- unused | leaked (gszabi99 uniquement)
    status TEXT NOT NULL DEFAULT 'unused',-- unused | added_to_game | removed_from_files
    note TEXT NOT NULL DEFAULT '',
    release_version TEXT NOT NULL DEFAULT '',
    first_seen_date TEXT NOT NULL DEFAULT '',
    first_seen_version TEXT NOT NULL DEFAULT '',
    image_url TEXT NOT NULL DEFAULT '',
    image_path TEXT NOT NULL DEFAULT '',   -- local copy, kept even if the site drops the entry
    user_edited INTEGER NOT NULL DEFAULT 0,
    tracked_at TEXT NOT NULL,
    status_changed_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_vehicle_uid ON vehicles(source, uid) WHERE uid IS NOT NULL;
CREATE TABLE IF NOT EXISTS images (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vehicle_id INTEGER NOT NULL REFERENCES vehicles(id) ON DELETE CASCADE,
    path TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vehicle_id INTEGER NOT NULL REFERENCES vehicles(id) ON DELETE CASCADE,
    ts TEXT NOT NULL,
    text TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS game_additions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    name_norm TEXT NOT NULL,
    uid TEXT NOT NULL,
    category TEXT NOT NULL,
    nation TEXT NOT NULL,
    version TEXT NOT NULL DEFAULT '',
    date TEXT NOT NULL,
    UNIQUE(uid, date)
);
CREATE TABLE IF NOT EXISTS wt_api_vehicles (
    identifier TEXT PRIMARY KEY,
    country TEXT NOT NULL DEFAULT '',
    vehicle_type TEXT NOT NULL DEFAULT '',
    first_seen TEXT NOT NULL,
    baseline INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS api_match_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vehicle_id INTEGER NOT NULL REFERENCES vehicles(id) ON DELETE CASCADE,
    identifier TEXT NOT NULL,
    version TEXT NOT NULL DEFAULT '',
    detected_at TEXT NOT NULL,
    decision TEXT NOT NULL DEFAULT 'pending',
    previous_status TEXT NOT NULL DEFAULT '',
    previous_release_version TEXT NOT NULL DEFAULT '',
    UNIQUE(vehicle_id, identifier)
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""


VEHICLE_COLS = {
    "id", "name", "name_norm", "uid", "nation", "category", "source", "origin", "status", "note",
    "release_version", "first_seen_date", "first_seen_version", "image_url", "user_edited",
    "tracked_at", "status_changed_at",
}


def _backup_legacy_db(path: Path):
    """A leaks.db written by an older version has a different schema: back it up and return
    its manual leaks (and their screenshots) so they can be restored into the new database."""
    if not path.exists():
        return None
    old = sqlite3.connect(path)
    old.row_factory = sqlite3.Row
    try:
        cols = {r[1] for r in old.execute("PRAGMA table_info(vehicles)")}
        if not cols or VEHICLE_COLS <= cols:
            return None            # empty database or already up to date
        manual, shots = [], {}
        try:
            if "source" in cols:
                manual = [dict(r) for r in old.execute("SELECT * FROM vehicles WHERE source='manual'")]
            for r in old.execute("SELECT * FROM images"):
                r = dict(r)
                shots.setdefault(r.get("vehicle_id"), []).append(r.get("path") or r.get("file") or "")
        except sqlite3.Error:
            pass
    finally:
        old.close()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    for suffix in ("", "-wal", "-shm"):
        f = path.with_name(path.name + suffix)
        if f.exists():
            f.rename(path.with_name(f"{path.name}.bak-{stamp}{suffix}"))
    print(f"Old database backed up as {path.name}.bak-{stamp}", file=sys.stderr)
    return manual, shots


def _restore_legacy(conn: sqlite3.Connection, legacy) -> None:
    manual, shots = legacy
    ts = now()
    with conn:
        for r in manual:
            name = str(r.get("name") or "").strip()
            if not name:
                continue
            cat = r.get("category") if r.get("category") in CATEGORIES else "Other"
            status = r.get("status") if r.get("status") in STATUS_CLASS else "unused"
            nation = str(r.get("nation") or UNKNOWN_NATION)
            cur = conn.execute(
                """INSERT INTO vehicles(name,name_norm,nation,category,source,status,note,release_version,
                   first_seen_date,tracked_at,status_changed_at) VALUES (?,?,?,?, 'manual',?,?,?,?,?,?)""",
                (name, norm_name(name), nation, cat, status, str(r.get("note") or ""),
                 str(r.get("release_version") or ""), ts[:10], ts, ts),
            )
            log_event(conn, cur.lastrowid, "restored", ts)
            for p in shots.get(r.get("id"), []):
                if p and Path(p).is_file():
                    conn.execute("INSERT INTO images(vehicle_id, path) VALUES (?,?)", (cur.lastrowid, p))


def connect(path: Path | None = None) -> sqlite3.Connection:
    path = path or DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    legacy = _backup_legacy_db(path)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    review_cols = {r[1] for r in conn.execute("PRAGMA table_info(api_match_reviews)")}
    if "previous_status" not in review_cols:
        conn.execute("ALTER TABLE api_match_reviews ADD COLUMN previous_status TEXT NOT NULL DEFAULT ''")
    if "previous_release_version" not in review_cols:
        conn.execute("ALTER TABLE api_match_reviews ADD COLUMN previous_release_version TEXT NOT NULL DEFAULT ''")
    if "image_path" not in {r[1] for r in conn.execute("PRAGMA table_info(vehicles)")}:
        conn.execute("ALTER TABLE vehicles ADD COLUMN image_path TEXT NOT NULL DEFAULT ''")
    if legacy:
        _restore_legacy(conn, legacy)
    _restore_confirmed(conn)
    return conn


def _confirmed_key(source: str, uid: str) -> str:
    return f"confirmed.{source}|{uid}"


def is_confirmed_in_game(conn, source: str, uid: str) -> bool:
    """True if the user confirmed an API match for this synced entry."""
    return conn.execute("SELECT 1 FROM meta WHERE key=?", (_confirmed_key(source, uid),)).fetchone() is not None


def _remember_confirmed(conn, source: str, uid: str) -> None:
    conn.execute("INSERT OR IGNORE INTO meta(key,value) VALUES (?,?)", (_confirmed_key(source, uid), now()))


def _restore_confirmed(conn) -> None:
    """Backfill matches confirmed by older versions, which a later sync could revert."""
    rows = conn.execute(
        """SELECT v.id, v.source, v.uid, v.status, r.identifier, r.version FROM api_match_reviews r
           JOIN vehicles v ON v.id=r.vehicle_id WHERE r.decision='confirmed' AND v.uid IS NOT NULL""").fetchall()
    with conn:
        for r in rows:
            if is_confirmed_in_game(conn, r["source"], r["uid"]):
                continue
            _remember_confirmed(conn, r["source"], r["uid"])
            if r["status"] != "added_to_game":
                _set_status(conn, r["id"], "added_to_game", "api_in_game", r["version"], identifier=r["identifier"])


def log_event(conn, vid: int, key: str, ts: str | None = None, **kw) -> None:
    conn.execute("INSERT INTO events(vehicle_id, ts, text) VALUES (?,?,?)",
                 (vid, ts or now(), json.dumps({"k": key, "a": kw}, ensure_ascii=False)))


def _set_status(conn, vid: int, status: str, key: str, version: str = "", ts: str | None = None, **kw) -> None:
    ts = ts or now()
    row = conn.execute("SELECT status FROM vehicles WHERE id=?", (vid,)).fetchone()
    previous = row["status"] if row else "unknown"
    conn.execute(
        "UPDATE vehicles SET status=?, status_changed_at=?, release_version=CASE WHEN ?<>'' THEN ? ELSE release_version END WHERE id=?",
        (status, ts, version, version, vid),
    )
    log_event(conn, vid, key, ts, previous_status=previous, new_status=status, version=version, **kw)


# --------------------------------------------------------------------------- #
#  Local image cache
# --------------------------------------------------------------------------- #
def download_image(url: str) -> Path | None:
    """Download an image once into IMG_DIR/site: that file is the permanent copy."""
    ext = Path(url.split("?")[0]).suffix.lower()
    ext = ext if ext in (".png", ".jpg", ".jpeg", ".webp", ".gif") else ".png"
    dest = IMG_DIR / "site" / (hashlib.sha1(url.encode()).hexdigest()[:20] + ext)
    if dest.is_file() and dest.stat().st_size > 0:
        return dest
    if not url.startswith("http"):            # local file (feed read from disk)
        src = Path(url)
        if not src.is_file():
            return None
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        return dest
    try:
        r = requests.get(url, timeout=30, headers={"User-Agent": "wt-leak-tracker/1.0"})
        r.raise_for_status()
        if not r.headers.get("content-type", "image/").startswith("image/") or len(r.content) > 25_000_000:
            return None
    except requests.RequestException:
        return None
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    tmp.write_bytes(r.content)
    tmp.replace(dest)
    return dest


def cache_images(conn: sqlite3.Connection, only_id: int | None = None, workers: int = 6) -> int:
    """Fetch the images of gszabi99 entries that have no local copy yet. Returns how many arrived."""
    sql = "SELECT id, image_url, image_path FROM vehicles WHERE source IN ('gszabi99','community') AND image_url<>''"
    rows = [r for r in conn.execute(sql + (" AND id=?" if only_id else ""), (only_id,) if only_id else ())
            if not (r["image_path"] and Path(r["image_path"]).is_file())]
    if not rows:
        return 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        paths = list(pool.map(lambda r: download_image(r["image_url"]), rows))
    n = 0
    with conn:
        for r, p in zip(rows, paths):
            if p is not None:
                conn.execute("UPDATE vehicles SET image_path=? WHERE id=?", (str(p), r["id"]))
                n += 1
    return n


def cache_vehicle_image(vid: int) -> bool:
    conn = connect()
    try:
        cache_images(conn, only_id=vid)
        row = conn.execute("SELECT image_path FROM vehicles WHERE id=?", (vid,)).fetchone()
        return bool(row and row["image_path"] and Path(row["image_path"]).is_file())
    finally:
        conn.close()


# --------------------------------------------------------------------------- #
#  Community feed (leaks published by the maintainer) and housekeeping
# --------------------------------------------------------------------------- #
def get_setting(conn, key: str, default: str = "") -> str:
    r = conn.execute("SELECT value FROM meta WHERE key=?", ("setting." + key,)).fetchone()
    return r["value"] if r else default


def feed_id(name: str, category: str, nation: str) -> str:
    return hashlib.sha1(f"{norm_name(name)}|{category_group(category)}|{nation}".encode()).hexdigest()[:12]


def _join(base: str, ref: str) -> str:
    if ref.startswith("http"):
        return ref
    if base.startswith("http"):
        return urllib.parse.urljoin(base, ref)
    return str(Path(base).parent / ref)       # local feed file


def fetch_feed(url: str) -> dict:
    if url.startswith("http"):
        r = requests.get(url, timeout=30, headers={"User-Agent": "wt-leak-tracker/1.0"})
        r.raise_for_status()
        if len(r.content) > 5_000_000:
            raise ValueError("feed too large")
        data = r.json()
    else:
        data = json.loads(Path(url).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("format") != FEED_FORMAT:
        raise ValueError("not a wt-leeks feed")
    return data


def _norm_nation(n) -> str:
    return {x.lower(): x for x in NATIONS + [UNKNOWN_NATION]}.get(str(n or "").strip().lower(), str(n or "").strip() or UNKNOWN_NATION)


def _norm_cat(c) -> str:
    return {x.lower(): x for x in CATEGORIES}.get(str(c or "").strip().lower(), "Other")


def apply_feed(conn: sqlite3.Connection, feed: dict, url: str, ts: str | None = None) -> dict:
    """Merge the maintainer's feed into the database (source='community')."""
    ts = ts or now()
    cnt = dict(feed_new=0, feed_changed=0, feed_removed=0)
    leaks = [l for l in feed.get("leaks", []) if isinstance(l, dict) and str(l.get("name", "")).strip() and l.get("id")]
    manual_ids = {feed_id(r["name"], r["category"], r["nation"]): r["id"]
                  for r in conn.execute("SELECT id, name, category, nation FROM vehicles WHERE source='manual'")}
    prev = {r["uid"]: r for r in conn.execute("SELECT * FROM vehicles WHERE source='community'")}
    seen = set()
    with conn:
        for l in leaks:
            uid = "feed:" + str(l["id"])
            name = str(l["name"]).strip()
            nation, cat = _norm_nation(l.get("nation")), _norm_cat(l.get("category"))
            status = "added_to_game" if l.get("status") == "added_to_game" else "leaked"
            if str(l["id"]) in manual_ids:        # maintainer's own manual entry: no duplicate,
                vid = manual_ids[str(l["id"])]    # but its status still follows the feed
                seen.add(uid)                     # a community row sharing this id must not be archived
                if status == "added_to_game":
                    row = conn.execute("SELECT status FROM vehicles WHERE id=?", (vid,)).fetchone()
                    if row and row["status"] in ("unused", "leaked"):
                        _set_status(conn, vid, "added_to_game", "feed_in_game", str(l.get("version", "")), ts)
                        cnt["feed_changed"] += 1
                continue
            seen.add(uid)
            imgs = [_join(url, str(i)) for i in (l.get("images") or []) if i]
            main_img = imgs[0] if imgs else ""
            row = prev.get(uid)
            if row is None:
                if status == "added_to_game" or is_confirmed_in_game(conn, "community", uid):
                    continue                      # never resurrect something already in the game
                cur = conn.execute(
                    """INSERT INTO vehicles(name,name_norm,uid,nation,category,source,origin,status,note,
                       first_seen_date,image_url,tracked_at,status_changed_at)
                       VALUES (?,?,?,?,?,'community','',?,?,?,?,?,?)""",
                    (name, norm_name(name), uid, nation, cat, status, str(l.get("note", "")),
                     str(l.get("added") or ts[:10]), main_img, ts, ts))
                log_event(conn, cur.lastrowid, "feed_added", ts)
                cnt["feed_new"] += 1
                continue
            if not row["user_edited"]:
                conn.execute("UPDATE vehicles SET name=?, name_norm=?, nation=?, category=?, note=?, image_url=? WHERE id=?",
                             (name, norm_name(name), nation, cat, str(l.get("note", "")), main_img or row["image_url"], row["id"]))
            if status == "added_to_game" and row["status"] in ("unused", "leaked"):
                _set_status(conn, row["id"], "added_to_game", "feed_in_game", str(l.get("version", "")), ts)
                cnt["feed_changed"] += 1
            elif status == "leaked" and row["status"] == "unused":
                _set_status(conn, row["id"], "leaked", "feed_leaked", ts=ts)
                cnt["feed_changed"] += 1
            elif status == "leaked" and row["status"] == "removed_from_files":
                _set_status(conn, row["id"], "leaked", "feed_restored", ts=ts)
                cnt["feed_changed"] += 1
        if leaks or not any(r["status"] in ("unused", "leaked") for r in prev.values()):
            for uid, row in prev.items():         # dropped from the feed -> purged with its files
                if uid not in seen and row["status"] in ("unused", "leaked", "removed_from_files"):
                    vid = row["id"]
                    with conn:
                        conn.execute("DELETE FROM images WHERE vehicle_id=?", (vid,))
                        conn.execute("DELETE FROM vehicles WHERE id=?", (vid,))
                    shutil.rmtree(IMG_DIR / str(vid), ignore_errors=True)
                    p = row["image_path"]
                    if p and not conn.execute("SELECT 1 FROM vehicles WHERE image_path=?", (p,)).fetchone() \
                            and not conn.execute("SELECT 1 FROM images WHERE path=?", (p,)).fetchone():
                        Path(p).unlink(missing_ok=True)
                    cnt["feed_removed"] += 1
    # extra screenshots (the first image is the main one, handled by cache_images)
    by_uid = {r["uid"]: r["id"] for r in conn.execute("SELECT id, uid FROM vehicles WHERE source='community'")}
    for l in leaks:
        vid = by_uid.get("feed:" + str(l["id"]))
        extra = [_join(url, str(i)) for i in (l.get("images") or [])][1:]
        for u in extra:
            p = download_image(u) if vid else None
            if p and not conn.execute("SELECT 1 FROM images WHERE vehicle_id=? AND path=?", (vid, str(p))).fetchone():
                with conn:
                    conn.execute("INSERT INTO images(vehicle_id, path) VALUES (?,?)", (vid, str(p)))
    return cnt


def export_feed(conn: sqlite3.Connection, dest: Path) -> int:
    """Write dest/leaks_feed.json + dest/images/ from the manual leaks that are still relevant:
    unused ones, plus in-game ones for FEED_KEEP_DAYS so every app can flip them before they drop out."""
    dest = Path(dest)
    (dest / "images").mkdir(parents=True, exist_ok=True)
    cutoff = (datetime.now() - timedelta(days=FEED_KEEP_DAYS)).isoformat(timespec="seconds")
    rows = conn.execute(
        "SELECT * FROM vehicles WHERE source='manual' AND (status IN ('unused','leaked') OR (status='added_to_game' AND status_changed_at>=?))",
        (cutoff,)).fetchall()
    leaks = []
    for r in rows:
        imgs = []
        for im in conn.execute("SELECT path FROM images WHERE vehicle_id=? ORDER BY id", (r["id"],)):
            src = Path(im["path"])
            if not src.is_file():
                continue
            name = hashlib.sha1(src.read_bytes()).hexdigest()[:16] + (src.suffix.lower() or ".png")
            if not (dest / "images" / name).exists():
                shutil.copy2(src, dest / "images" / name)
            imgs.append("images/" + name)
        leaks.append(dict(id=feed_id(r["name"], r["category"], r["nation"]), name=r["name"], nation=r["nation"],
                          category=r["category"], note=r["note"], status=r["status"],
                          version=r["release_version"], added=r["first_seen_date"], images=imgs))
    feed = dict(format=FEED_FORMAT, version=1, updated=now(), leaks=leaks,
                nation_overrides={k: v for k, v in load_overrides().items()})
    (dest / "leaks_feed.json").write_text(json.dumps(feed, ensure_ascii=False, indent=1), encoding="utf-8")
    return len(leaks)


def purge_archived(conn: sqlite3.Connection, days: int) -> int:
    """Delete in-game / removed entries older than `days` (0 = keep forever), with their files."""
    if days <= 0:
        return 0
    cutoff = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
    rows = conn.execute("SELECT id, image_path FROM vehicles WHERE status NOT IN ('unused','leaked') AND status_changed_at<?", (cutoff,)).fetchall()
    for r in rows:
        shots = [i["path"] for i in conn.execute("SELECT path FROM images WHERE vehicle_id=?", (r["id"],))]
        with conn:
            conn.execute("DELETE FROM vehicles WHERE id=?", (r["id"],))
        shutil.rmtree(IMG_DIR / str(r["id"]), ignore_errors=True)
        for p in [r["image_path"], *shots]:
            if p and not conn.execute("SELECT 1 FROM vehicles WHERE image_path=?", (p,)).fetchone() \
                    and not conn.execute("SELECT 1 FROM images WHERE path=?", (p,)).fetchone():
                Path(p).unlink(missing_ok=True)
    return len(rows)


# --------------------------------------------------------------------------- #
#  Synchronisation
# --------------------------------------------------------------------------- #
def apply_sync(conn: sqlite3.Connection, items: list[dict], events: list[dict], overrides: dict | None = None) -> dict:
    """Met la base à jour depuis la page (liste actuelle + changelog). Idempotent."""
    if not items:
        raise SyncError(tr("sync.empty"))
    cnt = dict(new=0, in_game=0, removed=0, relisted=0, manual=0, additions=0)
    ts = now()
    for it in items:                       # manual / feed corrections win over the guess
        ov = (overrides or {}).get(it["name"].strip().lower())
        if ov:
            it["nation"] = _norm_nation(ov)

    prev = conn.execute("SELECT * FROM vehicles WHERE source='gszabi99'").fetchall()
    prev_unused = [r for r in prev if r["status"] == "unused"]
    if len(prev_unused) > 20 and len(items) < 0.5 * len(prev_unused):
        raise SyncError(tr("sync.suspect", got=len(items), known=len(prev_unused)))

    with conn:
        # 1. mémoire des ajouts en jeu (sert au matching des leaks manuels)
        for e in events:
            if e["action"] == "removed" and e["reason_class"] == "in_game":
                cur = conn.execute(
                    "INSERT OR IGNORE INTO game_additions(name,name_norm,uid,category,nation,version,date) VALUES (?,?,?,?,?,?,?)",
                    (e["name"], norm_name(e["name"]), e["uid"], e["category"], e["nation"], e["version"], e["date"]),
                )
                cnt["additions"] += cur.rowcount

        # 2. liste actuelle : nouveautés / réapparitions
        by_uid = {r["uid"]: r for r in prev}
        snap_uids = set()
        for it in items:
            snap_uids.add(it["uid"])
            row = by_uid.get(it["uid"])
            ev_key = "detected_leaked" if it["origin"] == "leaked" else "detected_files"
            confirmed = is_confirmed_in_game(conn, "gszabi99", it["uid"])
            if row is None:
                if confirmed:
                    continue                  # confirmed in game, then purged: do not bring it back
                cur = conn.execute(
                    """INSERT INTO vehicles(name,name_norm,uid,nation,category,source,origin,status,note,
                       first_seen_date,first_seen_version,image_url,tracked_at,status_changed_at)
                       VALUES (?,?,?,?,?,'gszabi99',?,'unused',?,?,?,?,?,?)""",
                    (it["name"], norm_name(it["name"]), it["uid"], it["nation"], it["category"], it["origin"],
                     it["note"], it["first_seen_date"], it["first_seen_version"], it["image_url"], ts, ts),
                )
                log_event(conn, cur.lastrowid, ev_key, ts)
                cnt["new"] += 1
                continue
            fields = dict(image_url=it["image_url"], first_seen_date=it["first_seen_date"],
                          first_seen_version=it["first_seen_version"], origin=it["origin"])
            if not row["user_edited"]:
                fields.update(name=it["name"], nation=it["nation"], category=it["category"])
                if not row["note"]:
                    fields["note"] = it["note"]
            sets = ", ".join(f"{k}=?" for k in fields)
            conn.execute(f"UPDATE vehicles SET {sets} WHERE id=?", (*fields.values(), row["id"]))
            if row["status"] != "unused" and not (confirmed and row["status"] == "added_to_game"):
                _set_status(conn, row["id"], "unused", "relisted", ts=ts)
                cnt["relisted"] += 1

        # 3. disparus de la liste : ajoutés en jeu ou retirés des fichiers ?
        removals = [e for e in events if e["action"] == "removed"]
        for row in prev_unused:
            if row["uid"] in snap_uids:
                continue
            grp = category_group(row["category"])
            cands = [e for e in removals if category_group(e["category"]) == grp
                     and (e["uid"] == row["uid"] or norm_name(e["name"]) == row["name_norm"])]
            ev = max(cands, key=lambda e: e["date"]) if cands else None
            if ev and ev["reason_class"] == "in_game":
                _set_status(conn, row["id"], "added_to_game", "in_game_site", ev["version"], ts, date=ev["date"])
                cnt["in_game"] += 1
            else:
                if ev and ev["reason"]:
                    _set_status(conn, row["id"], "removed_from_files", "removed_reason", ts=ts, reason=ev["reason"])
                else:
                    _set_status(conn, row["id"], "removed_from_files", "removed_unknown", ts=ts)
                cnt["removed"] += 1

        # 4. leaks manuels : correspondance avec les ajouts en jeu connus
        cnt["manual"] = match_manual(conn, ts)
        conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES ('last_sync', ?)", (ts,))
    return cnt


def match_manual(conn: sqlite3.Connection, ts: str | None = None) -> int:
    ts = ts or now()
    adds = conn.execute("SELECT * FROM game_additions").fetchall()
    if not adds:
        return 0
    n = 0
    for v in conn.execute("SELECT * FROM vehicles WHERE source='manual' AND status='unused'").fetchall():
        cutoff = (date.fromisoformat(v["tracked_at"][:10]) - timedelta(days=MATCH_GRACE_DAYS)).isoformat()
        grp = category_group(v["category"])
        best, best_score = None, 0.0
        for a in adds:
            if a["date"] < cutoff or category_group(a["category"]) != grp:
                continue
            s = match_score(v["name"], a["name"])
            if s > best_score or (s == best_score and best and a["date"] > best["date"]):
                best, best_score = a, s
        if best is not None and best_score >= FUZZY_THRESHOLD:
            _set_status(conn, v["id"], "added_to_game", "auto_match", best["version"], ts,
                        name=best["name"], date=best["date"], score=f"{best_score:.0%}")
            n += 1
    return n


# --------------------------------------------------------------------------- #
#  WT Vehicles API: détecte les nouveaux identifiants entre deux synchronisations
# --------------------------------------------------------------------------- #
WT_API_BASE = "https://wtvehiclesapi.duckdns.org/api"
WT_API_TIMEOUT = 30
WT_API_COUNTRIES = {
    "usa": "USA", "germany": "Germany", "ussr": "USSR", "britain": "Britain",
    "japan": "Japan", "china": "China", "italy": "Italy", "france": "France",
    "sweden": "Sweden", "israel": "Israel",
}
WT_API_TYPES = {
    "Aircraft": {"fighter", "assault", "bomber"},
    "Helicopters": {"attack_helicopter", "utility_helicopter"},
    "Ground": {"tank", "light_tank", "medium_tank", "heavy_tank", "tank_destroyer",
               "spaa", "lbv", "mbv", "hbv", "exoskeleton"},
    "Naval": {"ship", "destroyer", "light_cruiser", "boat", "heavy_boat", "barge",
              "frigate", "heavy_cruiser", "battlecruiser", "battleship", "submarine"},
}


def fetch_wt_api_vehicles() -> list[dict]:
    """Fetch the complete API catalogue. The API caps each page at 200 entries."""
    out, page = [], 0
    while page < 100:
        r = requests.get(
            WT_API_BASE + "/vehicles",
            params={"limit": 200, "page": page, "excludeEventVehicles": "false",
                    "excludeKillstreak": "true"},
            timeout=WT_API_TIMEOUT,
            headers={"User-Agent": "WT-Leaks-Tracker/1.0"},
        )
        r.raise_for_status()
        batch = r.json()
        if not isinstance(batch, list):
            raise ValueError("WT Vehicles API returned an unexpected response")
        if not batch:
            if page == 0:
                raise ValueError("WT Vehicles API returned an empty vehicle list")
            break
        out.extend(v for v in batch if isinstance(v, dict) and v.get("identifier"))
        if len(batch) < 200:
            break
        page += 1
    if page >= 100:
        raise ValueError("WT Vehicles API pagination limit reached")
    if not out:
        raise ValueError("WT Vehicles API returned no usable vehicle identifiers")
    return out


def _wt_api_match_score(name: str, identifier: str) -> int:
    """Match only a complete normalized name inside the API identifier."""
    ident = _plain(identifier.replace("_", " "))
    scores = [len(v) for v in name_variants(name)
              if len(v) >= 4 and re.search(r"(?<![a-z0-9])" + re.escape(v) + r"(?![a-z0-9])", ident)]
    return max(scores, default=0)


def _wt_api_category_matches(category: str, vehicle_type: str) -> bool:
    if category in ("Aircraft", "Helicopters", "Ground", "Naval"):
        return vehicle_type in WT_API_TYPES[category]
    return False


def _wt_api_detail_version(identifier: str) -> str:
    """The detail endpoint exposes the exact datamine/game version for this vehicle."""
    try:
        url = WT_API_BASE + "/vehicles/" + urllib.parse.quote(identifier, safe="")
        r = requests.get(url, timeout=WT_API_TIMEOUT,
                         headers={"User-Agent": "WT-Leaks-Tracker/1.0"})
        r.raise_for_status()
        data = r.json()
        return str(data.get("version") or "") if isinstance(data, dict) else ""
    except (requests.RequestException, ValueError, TypeError):
        return ""


def apply_wt_api_sync(conn: sqlite3.Connection) -> dict:
    """Use newly appearing API identifiers to flip only confidently matched tracked leaks."""
    catalogue = fetch_wt_api_vehicles()
    ts = now()
    existing = {r["identifier"]: r for r in conn.execute("SELECT * FROM wt_api_vehicles")}
    first_run = not existing
    new_records = [v for v in catalogue if str(v["identifier"]) not in existing]
    additions = []
    for v in catalogue:
        identifier = str(v["identifier"])
        if identifier in existing:
            continue
        additions.append((identifier, str(v.get("country") or "").lower(),
                          str(v.get("vehicle_type") or ""), ts, 1 if first_run else 0))

    # First sync is a baseline, not evidence of a recent in-game addition.
    # On later syncs, only identifiers first appearing after a leak was tracked can match.
    if additions:
        with conn:
            conn.executemany(
                "INSERT OR IGNORE INTO wt_api_vehicles(identifier,country,vehicle_type,first_seen,baseline) VALUES (?,?,?,?,?)",
                additions,
            )

    if first_run or not new_records:
        return {"api_in_game": 0, "api_new": len(new_records), "api_baseline": len(catalogue) if first_run else 0}

    # Keep the API snapshot in the DB and match by identifier, country and vehicle class.
    eligible = [v for v in catalogue if str(v["identifier"]) not in existing]
    leaks = conn.execute("SELECT * FROM vehicles WHERE status IN ('unused','leaked')").fetchall()
    matched, claimed = 0, set()
    for leak in leaks:
        candidates = []
        for api_v in eligible:
            identifier = str(api_v["identifier"])
            if identifier in claimed:
                continue
            nation = WT_API_COUNTRIES.get(str(api_v.get("country") or "").lower(), UNKNOWN_NATION)
            vtype = str(api_v.get("vehicle_type") or "")
            if leak["nation"] != UNKNOWN_NATION and nation != leak["nation"]:
                continue
            if not _wt_api_category_matches(leak["category"], vtype):
                continue
            score = _wt_api_match_score(leak["name"], identifier)
            if score:
                candidates.append((score, identifier, api_v))
        if not candidates:
            continue
        best_score = max(c[0] for c in candidates)
        best = [c for c in candidates if c[0] == best_score]
        if len(best) != 1:
            continue                         # ambiguous identifiers are never auto-marked
        _, identifier, api_v = best[0]
        version = _wt_api_detail_version(identifier)
        with conn:
            conn.execute(
                "INSERT OR IGNORE INTO api_match_reviews(vehicle_id,identifier,version,detected_at,decision) VALUES (?,?,?,?,'pending')",
                (leak["id"], identifier, version, ts),
            )
            log_event(conn, leak["id"], "api_match_pending", ts,
                      identifier=identifier, version=version or tr("d.unknown"))
        claimed.add(identifier)
        matched += 1
    return {"api_review": matched, "api_in_game": 0, "api_new": len(new_records), "api_baseline": 0}


def run_sync(html: str | None = None, db_path: Path | None = None, on_applied=None, download: bool = True) -> dict:
    """Site sync + community feed, then housekeeping, then image download (best effort)."""
    items, events = parse_site(html if html is not None else fetch_site())
    conn = connect(db_path)
    try:
        feed, feed_url, feed_error = None, get_setting(conn, "feed_url", DEFAULT_FEED_URL).strip(), ""
        overrides = load_overrides()
        if feed_url:
            try:
                feed = fetch_feed(feed_url)
                overrides = {**{str(k).strip().lower(): str(v) for k, v in (feed.get("nation_overrides") or {}).items()},
                             **overrides}
            except Exception as e:             # feed down: the site data still syncs
                feed_error = str(e) or e.__class__.__name__
        counts = apply_sync(conn, items, events, overrides)
        counts.update(feed_new=0, feed_changed=0, feed_removed=0, feed_error=feed_error)
        if feed is not None:
            counts.update(apply_feed(conn, feed, feed_url))
        counts.update(api_in_game=0, api_new=0, api_baseline=0, api_error="")
        try:
            counts.update(apply_wt_api_sync(conn))
        except Exception as e:             # API down: gszabi99 and community sync remain usable
            counts["api_error"] = str(e) or e.__class__.__name__
        counts["purged"] = purge_archived(conn, int(get_setting(conn, "archive_days", str(DEFAULT_ARCHIVE_DAYS)) or 0))
        if on_applied:
            on_applied(counts)
        if download:
            try:
                cache_images(conn)
            except Exception:   # images are best-effort; retried on the next sync
                pass
        return counts
    finally:
        conn.close()


def format_counts(c: dict) -> str:
    out = tr("sync.counts", new=c["new"], in_game=c["in_game"], removed=c["removed"], manual=c["manual"])
    if c.get("feed_new"):
        out += " · " + tr("sync.feed", n=c["feed_new"])
    if c.get("feed_error"):
        out += " · " + tr("sync.feed_error", err=c["feed_error"])
    if c.get("api_review"):
        out += " · " + tr("sync.api_review", n=c["api_review"])
    if c.get("api_in_game"):
        out += " · " + tr("sync.api_in_game", n=c["api_in_game"])
    if c.get("api_error"):
        out += " · " + tr("sync.api_error", err=c["api_error"])
    return out


# --------------------------------------------------------------------------- #
#  Accès base pour l'interface
# --------------------------------------------------------------------------- #
def nation_key(n: str):
    if n in NATIONS:
        return (0, NATIONS.index(n), "")
    return (2, 0, n) if n == UNKNOWN_NATION else (1, 0, n.lower())


def category_key(c: str):
    return CATEGORIES.index(c) if c in CATEGORIES else len(CATEGORIES)


class Store:
    def __init__(self, path: Path | None = None):
        self.conn = connect(path)

    def vehicles(self):
        return [dict(r) for r in self.conn.execute("SELECT * FROM vehicles")]

    def vehicle(self, vid: int):
        r = self.conn.execute("SELECT * FROM vehicles WHERE id=?", (vid,)).fetchone()
        return dict(r) if r else None

    def images(self, vid: int):
        return [dict(r) for r in self.conn.execute("SELECT * FROM images WHERE vehicle_id=? ORDER BY id", (vid,))]

    def events(self, vid: int):
        return [dict(r) for r in self.conn.execute("SELECT * FROM events WHERE vehicle_id=? ORDER BY id DESC", (vid,))]

    def last_sync(self) -> str:
        r = self.conn.execute("SELECT value FROM meta WHERE key='last_sync'").fetchone()
        return r["value"] if r else ""

    def get_setting(self, key: str, default: str = "") -> str:
        return get_setting(self.conn, key, default)

    def export_feed(self, dest: Path) -> int:
        return export_feed(self.conn, dest)

    def set_setting(self, key: str, value: str) -> None:
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES (?,?)", ("setting." + key, value))

    def add_manual(self, name: str, nation: str, category: str, note: str, images: list[Path],
                   event: str = "manual_added") -> int:
        ts = now()
        with self.conn:
            cur = self.conn.execute(
                """INSERT INTO vehicles(name,name_norm,nation,category,source,status,note,first_seen_date,
                   tracked_at,status_changed_at) VALUES (?,?,?,?, 'manual','unused',?,?,?,?)""",
                (name, norm_name(name), nation, category, note, ts[:10], ts, ts),
            )
            vid = cur.lastrowid
            log_event(self.conn, vid, event, ts)
            match_manual(self.conn, ts)   # peut déjà correspondre à un ajout connu
        self.add_images(vid, images)
        return vid

    def update(self, vid: int, name: str, nation: str, category: str, note: str) -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE vehicles SET name=?, name_norm=?, nation=?, category=?, note=?, user_edited=1 WHERE id=?",
                (name, norm_name(name), nation, category, note, vid),
            )
            log_event(self.conn, vid, "edited")

    def delete(self, vid: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM vehicles WHERE id=?", (vid,))
        shutil.rmtree(IMG_DIR / str(vid), ignore_errors=True)

    def mark_in_game(self, vid: int, version: str) -> None:
        with self.conn:
            if version:
                _set_status(self.conn, vid, "added_to_game", "marked_v", version, ver=version)
            else:
                _set_status(self.conn, vid, "added_to_game", "marked")

    def api_review(self, vid: int):
        row = self.conn.execute(
            """SELECT r.*, a.country, a.vehicle_type FROM api_match_reviews r
               LEFT JOIN wt_api_vehicles a ON a.identifier=r.identifier
               WHERE r.vehicle_id=? ORDER BY r.detected_at DESC, r.id DESC LIMIT 1""", (vid,)
        ).fetchone()
        return dict(row) if row else None

    def decide_api_review(self, vid: int, accept: bool) -> None:
        with self.conn:
            row = self.conn.execute(
                "SELECT * FROM api_match_reviews WHERE vehicle_id=? AND decision='pending' ORDER BY detected_at DESC, id DESC LIMIT 1",
                (vid,),
            ).fetchone()
            if not row:
                return
            if accept:
                vehicle = self.vehicle(vid)
                self.conn.execute(
                    "UPDATE api_match_reviews SET previous_status=?, previous_release_version=? WHERE id=?",
                    (vehicle["status"], vehicle["release_version"], row["id"]),
                )
                _set_status(self.conn, vid, "added_to_game", "api_in_game", row["version"],
                            identifier=row["identifier"])
                if vehicle["uid"]:
                    _remember_confirmed(self.conn, vehicle["source"], vehicle["uid"])
                decision = "confirmed"
            else:
                log_event(self.conn, vid, "api_match_rejected", identifier=row["identifier"])
                decision = "rejected"
            self.conn.execute("UPDATE api_match_reviews SET decision=? WHERE id=?", (decision, row["id"]))

    def undo_api_review(self, vid: int) -> bool:
        with self.conn:
            row = self.conn.execute(
                """SELECT * FROM api_match_reviews WHERE vehicle_id=? AND decision IN ('confirmed','rejected')
                   ORDER BY detected_at DESC, id DESC LIMIT 1""", (vid,)
            ).fetchone()
            if not row:
                return False
            vehicle = self.vehicle(vid)
            if row["decision"] == "confirmed":
                previous_status = row["previous_status"]
                has_snapshot = bool(previous_status)
                previous_version = row["previous_release_version"]
                if not has_snapshot:
                    for event in self.conn.execute(
                        "SELECT text FROM events WHERE vehicle_id=? ORDER BY id DESC", (vid,)
                    ):
                        try:
                            data = json.loads(event["text"])
                        except (TypeError, ValueError):
                            continue
                        args = data.get("a", {})
                        if data.get("k") == "api_in_game" and args.get("identifier") == row["identifier"]:
                            previous_status = args.get("previous_status") or "unused"
                            break
                previous_status = previous_status or "unused"
                if has_snapshot:
                    self.conn.execute(
                        "UPDATE vehicles SET status=?, status_changed_at=?, release_version=? WHERE id=?",
                        (previous_status, now(), previous_version, vid),
                    )
                else:
                    self.conn.execute(
                        "UPDATE vehicles SET status=?, status_changed_at=? WHERE id=?",
                        (previous_status, now(), vid),
                    )
                log_event(self.conn, vid, "api_review_undone", identifier=row["identifier"],
                          restored_status=previous_status)
                if vehicle["uid"]:
                    self.conn.execute("DELETE FROM meta WHERE key=?", (_confirmed_key(vehicle["source"], vehicle["uid"]),))
            else:
                log_event(self.conn, vid, "api_review_undone", identifier=row["identifier"],
                          restored_status=vehicle["status"])
            self.conn.execute(
                "UPDATE api_match_reviews SET decision='pending', previous_status='', previous_release_version='' WHERE id=?",
                (row["id"],),
            )
            return True

    def add_images(self, vid: int, paths: list[Path]) -> None:
        if not paths:
            return
        dest = IMG_DIR / str(vid)
        dest.mkdir(parents=True, exist_ok=True)
        with self.conn:
            for p in paths:
                p = Path(p)
                target = dest / f"{uuid.uuid4().hex[:8]}_{p.name}"
                shutil.copy2(p, target)
                self.conn.execute("INSERT INTO images(vehicle_id, path) VALUES (?,?)", (vid, str(target)))
            log_event(self.conn, vid, "shots", n=len(paths))

    def import_leaks(self, path: Path) -> tuple[int, int]:
        """Import a wt-leeks JSON file. Returns (added, skipped_duplicates).

        {"format": "wt-leeks-import", "version": 1, "leaks": [
            {"name": "...", "nation": "USA", "category": "Ground", "note": "...", "source_url": "...",
             "status": "unused" | "added_to_game", "version": "2.61.0.42",
             "images": [{"filename": "shot.png", "data_b64": "..."}  |  "relative/path.png"]}]}
        """
        path = Path(path)
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("format") != "wt-leeks-import":
            raise ValueError(tr("import.bad"))
        nations = {n.lower(): n for n in NATIONS + [UNKNOWN_NATION]}
        cats = {c.lower(): c for c in CATEGORIES}
        tmp = DATA_DIR / "tmp" / "import"
        tmp.mkdir(parents=True, exist_ok=True)
        added = skipped = 0
        try:
            for it in data.get("leaks", []):
                name = str(it.get("name", "")).strip()
                if not name:
                    continue
                nation = nations.get(str(it.get("nation", "")).strip().lower(), UNKNOWN_NATION)
                cat = cats.get(str(it.get("category", "")).strip().lower(), "Other")
                note = " ".join(x for x in (str(it.get("note", "")).strip(), str(it.get("source_url", "")).strip()) if x)
                if self.conn.execute(
                    "SELECT 1 FROM vehicles WHERE source='manual' AND name_norm=? AND category=? AND nation=?",
                    (norm_name(name), cat, nation),
                ).fetchone():
                    skipped += 1
                    continue
                files: list[Path] = []
                for im in it.get("images", []):
                    try:
                        if isinstance(im, dict):
                            fn = Path(str(im.get("filename", "shot.png"))).name
                            if Path(fn).suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
                                fn += ".png"
                            target = tmp / f"{uuid.uuid4().hex[:8]}_{fn}"
                            target.write_bytes(base64.b64decode(im["data_b64"]))
                            files.append(target)
                        elif (path.parent / str(im)).is_file():
                            files.append(path.parent / str(im))
                    except (KeyError, ValueError, OSError):
                        continue
                vid = self.add_manual(name, nation, cat, note, files, event="imported")
                if it.get("status") == "added_to_game":
                    version = str(it.get("version", "")).strip()
                    with self.conn:
                        if version:
                            _set_status(self.conn, vid, "added_to_game", "marked_v", version, ver=version)
                        else:
                            _set_status(self.conn, vid, "added_to_game", "marked")
                added += 1
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        return added, skipped

    def remove_image(self, image_id: int) -> None:
        r = self.conn.execute("SELECT path FROM images WHERE id=?", (image_id,)).fetchone()
        if r:
            Path(r["path"]).unlink(missing_ok=True)
        with self.conn:
            self.conn.execute("DELETE FROM images WHERE id=?", (image_id,))


def _report_rows(store):
    rows = store.vehicles()
    rows.sort(key=lambda v: (category_key(v["category"]), nation_key(v["nation"]), v["name"].casefold()))
    return rows


def export_status_markdown(store, dest: Path) -> int:
    """Export a dated snapshot of the current tracker state as Markdown."""
    rows = _report_rows(store)
    stamp = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %Z").strip()
    labels = {key: status_label(key) for key in STATUS_CLASS}
    counts = {key: sum(v["status"] == key for v in rows) for key in labels}
    lines = ["# WT Leaks Tracker — leak report", "", f"Generated: {stamp}", "",
             f"**Total: {len(rows)}** · " + " · ".join(f"**{labels[k]}: {counts[k]}**" for k in labels),
             "", "| Vehicle | Nation | Category | Status | Game version | Last change |",
             "|---|---|---|---|---|---|"]
    for v in rows:
        cells = [v["name"], nation_display(v["nation"]), category_display(v["category"]),
                 labels.get(v["status"], v["status"]), v.get("release_version") or "—",
                 (v.get("status_changed_at") or "")[:10] or "—"]
        cells = [str(x).replace("|", r"\|").replace("\n", " ") for x in cells]
        lines.append("| " + " | ".join(cells) + " |")
        if v.get("note"):
            lines.append("  - Note: " + str(v["note"]).replace("\n", " "))
    Path(dest).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(rows)


def export_status_pdf(store, dest: Path) -> int:
    """Export a printable PDF snapshot using ReportLab."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle

    rows = _report_rows(store)
    labels = {key: status_label(key) for key in STATUS_CLASS}
    counts = {key: sum(v["status"] == key for v in rows) for key in labels}
    regular = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    bold = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    font_name, bold_name = "Helvetica", "Helvetica-Bold"
    if Path(regular).is_file() and Path(bold).is_file():
        pdfmetrics.registerFont(TTFont("WTReport", regular))
        pdfmetrics.registerFont(TTFont("WTReportBold", bold))
        font_name, bold_name = "WTReport", "WTReportBold"
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="WTReportCell", parent=styles["BodyText"], fontName=font_name,
                              fontSize=7, leading=9, wordWrap="CJK"))
    styles.add(ParagraphStyle(name="WTReportHead", parent=styles["BodyText"], fontName=bold_name,
                              fontSize=7, leading=9, textColor=colors.white))
    stamp = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %Z").strip()
    story = [Paragraph("WT Leaks Tracker — leak report", styles["Title"]), Spacer(1, 3*mm),
             Paragraph(escape(f"Generated: {stamp} · Total: {len(rows)} · " +
                              " · ".join(f"{labels[k]}: {counts[k]}" for k in labels)),
                       styles["BodyText"]), Spacer(1, 4*mm)]
    headings = ["Vehicle", "Nation", "Category", "Status", "Game version", "Last change"]
    data = [[Paragraph(escape(x), styles["WTReportHead"]) for x in headings]]
    for v in rows:
        vals = [v["name"], nation_display(v["nation"]), category_display(v["category"]),
                labels.get(v["status"], v["status"]), v.get("release_version") or "—",
                (v.get("status_changed_at") or "")[:10] or "—"]
        data.append([Paragraph(escape(str(x)), styles["WTReportCell"]) for x in vals])
    table = Table(data, repeatRows=1, colWidths=[72*mm, 34*mm, 32*mm, 43*mm, 35*mm, 30*mm])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#34495e")),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#bdc3c7")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f2f4f5")]),
        ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(table)
    SimpleDocTemplate(str(dest), pagesize=landscape(A4), rightMargin=12*mm,
                      leftMargin=12*mm, topMargin=12*mm, bottomMargin=12*mm).build(story)
    return len(rows)


# --------------------------------------------------------------------------- #
#  GTK4 / libadwaita interface
# --------------------------------------------------------------------------- #
CSS = """
.group-header { color: @accent_color; font-weight: bold; padding: 14px 12px 4px 12px; }
.badge { border-radius: 99px; padding: 1px 10px; font-size: smaller; font-weight: bold; }
.badge-unused  { background: alpha(@warning_bg_color, 0.25); color: @warning_color; }
.badge-leaked  { background: alpha(@accent_bg_color, 0.22); color: @accent_color; }
.badge-ingame  { background: alpha(@success_bg_color, 0.25); color: @success_color; }
.badge-removed { background: alpha(@error_bg_color, 0.25);   color: @error_color; }
.badge-source  { background: alpha(@window_fg_color, 0.10); }
.badge-new     { background: @accent_bg_color; color: @accent_fg_color; }
dropdown.filter-active > button { box-shadow: inset 0 0 0 2px @accent_color; }
.thumb-tile { min-width: 180px; min-height: 112px; }
.detail-hero { padding: 18px; border-radius: 14px; background: alpha(@accent_bg_color, 0.10); }
.detail-card { padding: 16px; border-radius: 12px; background: alpha(@window_fg_color, 0.045); }
.detail-section-title { font-weight: 700; font-size: 1.05em; }
.detail-value { font-weight: 600; }
.detail-meta-label { color: alpha(@window_fg_color, 0.68); font-size: 0.9em; }
.detail-timeline { padding: 8px 0; border-bottom: 1px solid alpha(@window_fg_color, 0.10); }
"""


def _label(text="", xalign=0.0, css=None, wrap=False, ellipsize=False):
    lab = Gtk.Label(label=text, xalign=xalign)
    if css:
        for c in ([css] if isinstance(css, str) else css):
            lab.add_css_class(c)
    if wrap:
        lab.set_wrap(True)
    if ellipsize:
        lab.set_ellipsize(3)  # Pango.EllipsizeMode.END
    return lab


def _badge(text, css):
    b = _label(text, 0.5, ["badge", css])
    b.set_valign(Gtk.Align.CENTER)
    return b


def _margins(widget, v=0, h=None):
    h = v if h is None else h
    widget.set_margin_top(v)
    widget.set_margin_bottom(v)
    widget.set_margin_start(h)
    widget.set_margin_end(h)


def _image_filters():
    flt = Gtk.FileFilter()
    flt.set_name(tr("images"))
    flt.add_mime_type("image/*")
    store = Gio.ListStore.new(Gtk.FileFilter)
    store.append(flt)
    return store


def confirm(parent, heading, body, ok_label, on_ok, destructive=False, extra=None):
    """Confirmation dialog (AdwAlertDialog if available, else AdwMessageDialog)."""
    appearance = Adw.ResponseAppearance.DESTRUCTIVE if destructive else Adw.ResponseAppearance.SUGGESTED
    if hasattr(Adw, "AlertDialog"):
        dlg = Adw.AlertDialog.new(heading, body)
        dlg.add_response("cancel", tr("btn.cancel"))
        dlg.add_response("ok", ok_label)
        dlg.set_response_appearance("ok", appearance)
        dlg.set_close_response("cancel")
        if extra is not None:
            dlg.set_extra_child(extra)

        def done(d, res):
            if d.choose_finish(res) == "ok":
                on_ok()

        dlg.choose(parent, None, done)
    else:
        dlg = Adw.MessageDialog.new(parent, heading, body)
        dlg.add_response("cancel", tr("btn.cancel"))
        dlg.add_response("ok", ok_label)
        dlg.set_response_appearance("ok", appearance)
        dlg.set_close_response("cancel")
        if extra is not None:
            dlg.set_extra_child(extra)
        dlg.connect("response", lambda d, r: on_ok() if r == "ok" else None)
        dlg.present()


def _escape_closes(win):
    ctl = Gtk.ShortcutController()
    ctl.add_shortcut(Gtk.Shortcut.new(Gtk.ShortcutTrigger.parse_string("Escape"),
                                      Gtk.CallbackAction.new(lambda *a: win.close() or True)))
    win.add_controller(ctl)


class LeakRow(Gtk.ListBoxRow):
    def __init__(self, v: dict, is_new: bool = False, has_api_review: bool = False):
        super().__init__()
        self.v = v
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        _margins(box, 8, 12)
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        left.set_hexpand(True)
        left.append(_label(v["name"], ellipsize=True))
        left.append(_label(self.subtitle(v), css=["dim-label", "caption"], ellipsize=True))
        box.append(left)
        if is_new:
            box.append(_badge(tr("badge.new"), "badge-new"))
        if has_api_review:
            box.append(_badge(tr("api.pending_badge"), "badge-leaked"))
        box.append(_badge(status_label(v["status"]), STATUS_CLASS[v["status"]]))
        self.set_child(box)

    @staticmethod
    def subtitle(v):
        if v["status"] == "added_to_game":
            bits = [tr("sub.in_game", date=v["status_changed_at"][:10])]
            if v["release_version"]:
                bits.append(f"v{v['release_version']}")
        else:
            bits = [tr("sub.tracked", date=v["tracked_at"][:10]) if v["source"] == "manual"
                    else tr("sub.seen", date=v["first_seen_date"] or v["tracked_at"][:10])]
            if v["first_seen_version"]:
                bits.append(f"v{v['first_seen_version']}")
        if v["source"] == "manual":
            bits.append(tr("sub.manual"))
        elif v["origin"] == "leaked":
            bits.append(tr("sub.leaked"))
        return " · ".join(bits)


class VehicleEditor(Adw.Window):
    """Add / edit a leak (name, nation, category, note, screenshots)."""

    def __init__(self, parent, store: Store, vehicle: dict | None, on_saved):
        super().__init__(transient_for=parent, modal=True)
        self.store, self.vehicle, self.on_saved, self.parent_win = store, vehicle, on_saved, parent
        self.pending: list[Path] = []
        self.set_title(tr("editor.edit") if vehicle else tr("editor.add"))
        self.set_default_size(520, 640)

        tv = Adw.ToolbarView()
        hb = Adw.HeaderBar()
        hb.set_show_start_title_buttons(False)
        hb.set_show_end_title_buttons(False)
        cancel = Gtk.Button(label=tr("btn.cancel"))
        cancel.connect("clicked", lambda *_: self.close())
        save = Gtk.Button(label=tr("btn.save"))
        save.add_css_class("suggested-action")
        save.connect("clicked", self.on_save)
        hb.pack_start(cancel)
        hb.pack_end(save)
        tv.add_top_bar(hb)

        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        _margins(page, 18)

        grp = Adw.PreferencesGroup()
        self.name_row = Adw.EntryRow(title=tr("f.name"))
        grp.add(self.name_row)
        self.nations = NATIONS + [UNKNOWN_NATION]
        self.nation_row = Adw.ComboRow(title=tr("f.nation"))
        self.nation_row.set_model(Gtk.StringList.new([nation_display(n) for n in self.nations]))
        grp.add(self.nation_row)
        self.cat_row = Adw.ComboRow(title=tr("f.category"))
        self.cat_row.set_model(Gtk.StringList.new([category_display(c) for c in CATEGORIES]))
        grp.add(self.cat_row)
        self.note_row = Adw.EntryRow(title=tr("f.note"))
        grp.add(self.note_row)
        page.append(grp)

        shots = Adw.PreferencesGroup(title=tr("d.screens"))
        btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        b_files = Gtk.Button(label=tr("f.choose"))
        b_files.connect("clicked", self.choose_files)
        b_paste = Gtk.Button(label=tr("f.paste"))
        b_paste.connect("clicked", self.paste_clipboard)
        btns.append(b_files)
        btns.append(b_paste)
        shots.add(btns)
        self.flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=3,
                                column_spacing=8, row_spacing=8)
        shots.add(self.flow)
        if vehicle:
            shots.set_description(tr("f.shots_desc"))
        page.append(shots)

        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_child(page)
        tv.set_content(scroll)
        self.set_content(tv)

        if vehicle:
            self.name_row.set_text(vehicle["name"])
            self.note_row.set_text(vehicle["note"])
            n = vehicle["nation"] if vehicle["nation"] in self.nations else UNKNOWN_NATION
            self.nation_row.set_selected(self.nations.index(n))
            if vehicle["category"] in CATEGORIES:
                self.cat_row.set_selected(CATEGORIES.index(vehicle["category"]))
        else:
            self.nation_row.set_selected(len(self.nations) - 1)
        _escape_closes(self)

    def refresh_pending(self):
        child = self.flow.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self.flow.remove(child)
            child = nxt
        for p in self.pending:
            pic = Gtk.Picture.new_for_filename(str(p))
            pic.set_size_request(140, 90)
            pic.set_can_shrink(True)
            pic.set_content_fit(Gtk.ContentFit.COVER)
            self.flow.append(pic)

    def choose_files(self, *_):
        dlg = Gtk.FileDialog()
        dlg.set_title(tr("d.screens"))
        dlg.set_filters(_image_filters())

        def done(d, res):
            try:
                files = d.open_multiple_finish(res)
            except GLib.Error:
                return
            for i in range(files.get_n_items()):
                path = files.get_item(i).get_path()
                if path:
                    self.pending.append(Path(path))
            self.refresh_pending()

        dlg.open_multiple(self, None, done)

    def paste_clipboard(self, *_):
        clip = self.get_clipboard()

        def done(c, res):
            try:
                tex = c.read_texture_finish(res)
            except GLib.Error:
                tex = None
            if tex is None:
                self.parent_win.toast(tr("t.no_clip"))
                return
            tmp = DATA_DIR / "tmp"
            tmp.mkdir(parents=True, exist_ok=True)
            path = tmp / f"capture_{datetime.now():%Y%m%d_%H%M%S}.png"
            tex.save_to_png(str(path))
            self.pending.append(path)
            self.refresh_pending()

        clip.read_texture_async(None, done)

    def on_save(self, *_):
        name = self.name_row.get_text().strip()
        if not name:
            self.parent_win.toast(tr("t.name_required"))
            return
        nation = self.nations[self.nation_row.get_selected()]
        cat = CATEGORIES[self.cat_row.get_selected()]
        note = self.note_row.get_text().strip()
        if self.vehicle:
            self.store.update(self.vehicle["id"], name, nation, cat, note)
            self.store.add_images(self.vehicle["id"], self.pending)
            vid = self.vehicle["id"]
        else:
            vid = self.store.add_manual(name, nation, cat, note, self.pending)
        self.close()
        self.on_saved(vid)


class SettingsWindow(Adw.Window):
    ARCHIVE_CHOICES = [0, 7, 30, 90]

    def __init__(self, parent, store: Store, on_language):
        super().__init__(transient_for=parent, modal=True)
        self.store, self.on_language, self.parent_win = store, on_language, parent
        self.set_title(tr("set.title"))
        self.set_default_size(480, 640)
        tv = Adw.ToolbarView()
        tv.add_top_bar(Adw.HeaderBar())
        page = Adw.PreferencesPage()

        grp = Adw.PreferencesGroup(title=tr("set.general"))
        self.codes = list(LANGS)
        self.lang_row = Adw.ComboRow(title=tr("set.language"), subtitle=tr("set.language_desc"))
        self.lang_row.set_model(Gtk.StringList.new([LANGS[c] for c in self.codes]))
        self.lang_row.set_selected(self.codes.index(LANG) if LANG in self.codes else 0)
        self.lang_row.connect("notify::selected", self._changed)
        grp.add(self.lang_row)
        self.arch_row = Adw.ComboRow(title=tr("set.archive"), subtitle=tr("set.archive_desc"))
        self.arch_row.set_model(Gtk.StringList.new(
            [tr("set.never") if d == 0 else tr("set.days", n=d) for d in self.ARCHIVE_CHOICES]))
        cur = int(self.store.get_setting("archive_days", str(DEFAULT_ARCHIVE_DAYS)) or 0)
        self.arch_row.set_selected(self.ARCHIVE_CHOICES.index(cur) if cur in self.ARCHIVE_CHOICES else 2)
        self.arch_row.connect("notify::selected", lambda r, _p: self.store.set_setting(
            "archive_days", str(self.ARCHIVE_CHOICES[r.get_selected()])))
        grp.add(self.arch_row)
        data = Adw.ActionRow(title=tr("set.data"), subtitle=GLib.markup_escape_text(str(DATA_DIR)))
        data.set_subtitle_selectable(True)
        grp.add(data)
        page.add(grp)

        feed = Adw.PreferencesGroup(title=tr("set.feed_group"), description=tr("set.feed_desc"))
        self.feed_row = Adw.EntryRow(title=tr("set.feed_url"))
        self.feed_row.set_show_apply_button(True)
        self.feed_row.set_text(self.store.get_setting("feed_url", DEFAULT_FEED_URL))
        self.feed_row.connect("apply", lambda r: self.store.set_setting("feed_url", r.get_text().strip()))
        feed.add(self.feed_row)
        page.add(feed)

        maint = Adw.PreferencesGroup(title=tr("set.maint"))
        exp = Adw.ActionRow(title=tr("set.export"), subtitle=tr("set.export_desc"))
        btn = Gtk.Button(label=tr("set.export"), valign=Gtk.Align.CENTER)
        btn.connect("clicked", self._export)
        exp.add_suffix(btn)
        maint.add(exp)
        for key, fmt in (("set.report_md", "md"), ("set.report_pdf", "pdf")):
            row = Adw.ActionRow(title=tr(key))
            button = Gtk.Button(label=tr(key), valign=Gtk.Align.CENTER)
            button.connect("clicked", self._export_report, fmt)
            row.add_suffix(button)
            maint.add(row)
        page.add(maint)

        tv.set_content(page)
        self.set_content(tv)
        _escape_closes(self)

    def _export(self, *_):
        dlg = Gtk.FileDialog()
        dlg.set_title(tr("set.export"))

        def done(d, res):
            try:
                folder = d.select_folder_finish(res)
            except GLib.Error:
                return
            try:
                n = self.store.export_feed(Path(folder.get_path()))
                self.parent_win.toast(tr("t.exported", n=n, path=folder.get_path()))
            except Exception as e:
                self.parent_win.toast(tr("t.export_fail", err=str(e) or e.__class__.__name__))

        dlg.select_folder(self, None, done)

    def _export_report(self, _button, fmt):
        dlg = Gtk.FileDialog()
        ext = ".md" if fmt == "md" else ".pdf"
        dlg.set_title(tr("set.report_md" if fmt == "md" else "set.report_pdf"))
        dlg.set_initial_name(f"wt-leaks-report-{date.today().isoformat()}{ext}")

        def done(d, res):
            try:
                target = d.save_finish(res)
            except GLib.Error:
                return
            try:
                path = Path(target.get_path())
                count = (export_status_markdown(self.store, path) if fmt == "md"
                         else export_status_pdf(self.store, path))
                self.parent_win.toast(tr("t.report_exported", n=count, path=str(path)))
            except Exception as e:
                self.parent_win.toast(tr("t.report_export_fail", err=str(e) or e.__class__.__name__))

        dlg.save(self, None, done)

    def _changed(self, row, _pspec):
        code = self.codes[row.get_selected()]
        if code == LANG:
            return
        self.store.set_setting("language", code)
        set_lang(code)
        self.close()
        self.on_language()


class LeakWindow(Adw.ApplicationWindow):
    def __init__(self, app, auto_sync: bool = True):
        super().__init__(application=app)
        self.app = app
        self.store = Store()
        self.syncing = False
        self.selected_id: int | None = None
        # filter state: raw values (None = all)
        self.f_group = self.f_cat = self.f_nation = None
        self.f_status = "active"          # in-game / removed leaks are hidden by default
        self.prev_seen = self.store.get_setting("last_seen", "")   # for the "New" badges
        self.store.set_setting("last_seen", now())
        self.vals_group = [None, "unused_assets", "community"]
        self.vals_cat = [None] + CATEGORIES
        self.vals_status = ["active", "api_review", None] + list(STATUS_CLASS)
        self.vals_nation = [None]
        self._updating_filters = False
        self._fetching: set[int] = set()
        self._failed: set[int] = set()
        self.pending_review_ids: set[int] = set()
        self.set_title(tr("app.title"))
        self.set_default_size(1240, 800)
        self._load_css()

        self.overlay = Adw.ToastOverlay()
        tv = Adw.ToolbarView()

        # title bar: import | search | sync, settings
        hb = Adw.HeaderBar()
        self.search = Gtk.SearchEntry(placeholder_text=tr("search.ph"), hexpand=True)
        self.search.set_size_request(360, -1)
        self.search.connect("search-changed", lambda *_: self.refilter())
        hb.set_title_widget(self.search)
        imp = Gtk.Button(icon_name="document-open-symbolic", tooltip_text=tr("tip.import"))
        imp.connect("clicked", lambda *_: self.import_file())
        hb.pack_start(imp)
        settings = Gtk.Button(icon_name="preferences-system-symbolic", tooltip_text=tr("tip.settings"))
        settings.connect("clicked", lambda *_: SettingsWindow(self, self.store, self.app.rebuild).present())
        hb.pack_end(settings)
        self.sync_btn = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text=tr("tip.sync"))
        self.sync_btn.connect("clicked", lambda *_: self.start_sync())
        self.spinner = Gtk.Spinner(visible=False)
        hb.pack_end(self.sync_btn)
        hb.pack_end(self.spinner)
        tv.add_top_bar(hb)

        # filter bar
        fb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        _margins(fb, 6, 12)
        self.dd_group = self._dropdown(
            fb, [tr("all.groups"), tr("group.unused_assets"), tr("group.community_leaks")], "f_group", "vals_group")
        self.dd_cat = self._dropdown(
            fb, [tr("all.cats")] + [category_display(c) for c in CATEGORIES], "f_cat", "vals_cat")
        self.dd_status = self._dropdown(
            fb, [tr("status.active"), tr("api.queue"), tr("all.status")] + [status_label(s) for s in STATUS_CLASS], "f_status", "vals_status")
        self._updating_filters = True
        self.dd_status.set_selected(0)    # "Active": unused + leaked
        self.dd_status.add_css_class("filter-active")
        self._updating_filters = False
        self.dd_nation = self._dropdown(fb, [tr("all.nations")], "f_nation", "vals_nation")
        self.count_lbl = _label("", 1.0, "dim-label")
        self.count_lbl.set_hexpand(True)
        fb.append(self.count_lbl)
        tv.add_top_bar(fb)

        # list (left) + detail (right)
        self.listbox = Gtk.ListBox()
        self.listbox.add_css_class("navigation-sidebar")
        self.listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.listbox.set_filter_func(self._filter)
        self.listbox.set_sort_func(self._sort)
        self.listbox.set_header_func(self._header)
        self.listbox.set_placeholder(_label(tr("no_results"), 0.5, "dim-label"))
        self.listbox.connect("row-selected", self.on_row_selected)
        left = Gtk.ScrolledWindow()
        left.set_child(self.listbox)

        self.detail_stack = Gtk.Stack()
        empty = Adw.StatusPage(icon_name="find-location-symbolic", title=tr("empty.title"),
                               description=tr("empty.desc"))
        self.detail_stack.add_named(empty, "empty")
        self.detail_scroll = Gtk.ScrolledWindow()
        self.detail_stack.add_named(self.detail_scroll, "detail")

        split = Adw.OverlaySplitView()
        split.set_sidebar(left)
        split.set_content(self.detail_stack)
        split.set_show_sidebar(True)
        split.set_min_sidebar_width(380)
        split.set_max_sidebar_width(560)
        split.set_sidebar_width_fraction(0.38)
        tv.set_content(split)

        self.overlay.set_child(tv)
        self.set_content(self.overlay)

        self.reload()
        if auto_sync:
            GLib.timeout_add(400, self._auto_sync)   # automatic sync at startup

    # -- UI helpers --
    def _load_css(self):
        prov = Gtk.CssProvider()
        try:
            prov.load_from_string(CSS)
        except AttributeError:
            prov.load_from_data(CSS.encode())
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def _dropdown(self, box, items, attr, vals_attr):
        dd = Gtk.DropDown.new_from_strings(items)
        dd.connect("notify::selected", self._on_filter_changed, attr, vals_attr)
        box.append(dd)
        return dd

    def toast(self, text: str):
        self.overlay.add_toast(Adw.Toast.new(text))

    def _auto_sync(self):
        self.start_sync()
        return False

    # -- filters / sort / headers --
    def _on_filter_changed(self, dd, _pspec, attr, vals_attr):
        if self._updating_filters:
            return
        setattr(self, attr, getattr(self, vals_attr)[dd.get_selected()])
        dd.remove_css_class("filter-active")
        if getattr(self, attr) is not None:
            dd.add_css_class("filter-active")
        self.refilter()

    def _filter(self, row) -> bool:
        v = row.v
        if self.f_group == "unused_assets" and not (v["source"] == "gszabi99" and v["origin"] == "unused"):
            return False
        if self.f_group == "community" and v["source"] != "community":
            return False
        if self.f_cat is not None and v["category"] != self.f_cat:
            return False
        if self.f_status == "active":
            if v["status"] not in ("unused", "leaked"):
                return False
        elif self.f_status == "api_review":
            if v["id"] not in self.pending_review_ids:
                return False
        elif self.f_status is not None and v["status"] != self.f_status:
            return False
        if self.f_nation is not None and v["nation"] != self.f_nation:
            return False
        q = _plain(self.search.get_text())
        if q and q not in _plain(f"{v['name']} {v['nation']} {nation_display(v['nation'])} {v['note']}"):
            return False
        return True

    def _sort(self, a, b) -> int:
        ka = (category_key(a.v["category"]), nation_key(a.v["nation"]), a.v["name_norm"])
        kb = (category_key(b.v["category"]), nation_key(b.v["nation"]), b.v["name_norm"])
        return (ka > kb) - (ka < kb)

    def _header(self, row, before):
        key = (row.v["category"], row.v["nation"])
        if before is None or (before.v["category"], before.v["nation"]) != key:
            row.set_header(_label(f"{category_display(row.v['category'])} · {nation_display(row.v['nation'])}",
                                  css="group-header"))
        else:
            row.set_header(None)

    def refilter(self):
        self.listbox.invalidate_filter()
        self.listbox.invalidate_headers()
        n = 0
        child = self.listbox.get_first_child()
        while child is not None:
            if isinstance(child, LeakRow) and self._filter(child):
                n += 1
            child = child.get_next_sibling()
        label = tr("count", n=n)
        if self.pending_review_ids:
            label += " · " + tr("api.queue") + ": " + str(len(self.pending_review_ids))
        self.count_lbl.set_label(label)

    # -- data --
    def reload(self, select_id: int | None = None):
        keep = select_id or self.selected_id
        child = self.listbox.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self.listbox.remove(child)
            child = nxt
        target = None
        nations = set()
        self.pending_review_ids = {r["vehicle_id"] for r in self.store.conn.execute(
            "SELECT vehicle_id FROM api_match_reviews WHERE decision='pending'")}
        for v in self.store.vehicles():
            row = LeakRow(v, bool(self.prev_seen) and v["status"] in ("unused", "leaked") and v["tracked_at"] > self.prev_seen,
                          has_api_review=v["id"] in self.pending_review_ids)
            self.listbox.append(row)
            nations.add(v["nation"])
            if v["id"] == keep:
                target = row
        # nation filter list
        self._updating_filters = True
        self.vals_nation = [None] + sorted(nations, key=nation_key)
        self.dd_nation.set_model(Gtk.StringList.new(
            [tr("all.nations")] + [nation_display(n) for n in self.vals_nation[1:]]))
        sel = self.vals_nation.index(self.f_nation) if self.f_nation in self.vals_nation else 0
        self.dd_nation.set_selected(sel)
        self.f_nation = self.vals_nation[sel]
        self._updating_filters = False
        self.refilter()
        if target is not None:
            self.listbox.select_row(target)
        else:
            self.selected_id = None
            self.detail_stack.set_visible_child_name("empty")

    def on_row_selected(self, _lb, row):
        if row is None:
            return
        self.selected_id = row.v["id"]
        self.show_detail(self.selected_id)

    # -- detail panel --
    def show_detail(self, vid: int):
        v = self.store.vehicle(vid)
        if not v:
            self.detail_stack.set_visible_child_name("empty")
            return

        clamp = Adw.Clamp(maximum_size=820)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        _margins(page, 20)
        clamp.set_child(page)

        # Hero: name, status and provenance are immediately readable.
        hero = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        hero.add_css_class("detail-hero")
        hero.append(_label(v["name"], css="title-1", wrap=True))
        badges = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=7)
        badges.set_homogeneous(False)
        badges.append(_badge(status_label(v["status"]), STATUS_CLASS[v["status"]]))
        src = tr("src." + v["source"]) + (tr("src.leaked_suffix") if v["origin"] == "leaked" else "")
        badges.append(_badge(src, "badge-source"))
        if v["origin"] == "unused":
            badges.append(_badge(tr("group.unused_assets"), "badge-source"))
        hero.append(badges)
        page.append(hero)

        # Main image stays prominent but does not dominate the information.
        local = v.get("image_path")
        if local and Path(local).is_file():
            page.append(self._picture(local, 680, 360))
        elif v["image_url"]:
            if vid in self._failed:
                miss = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
                miss.append(_label(tr("d.image_unavailable"), css="dim-label"))
                link = Gtk.Button(label=tr("d.src_image"))
                link.connect("clicked", lambda *_: Gtk.UriLauncher.new(v["image_url"]).launch(self, None, None))
                miss.append(link)
                page.append(miss)
            else:
                load = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
                load.append(Gtk.Spinner(spinning=True))
                load.append(_label(tr("d.image_loading"), css="dim-label"))
                page.append(load)
                self.fetch_image_async(vid)

        def section(title):
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
            card.add_css_class("detail-card")
            card.append(_label(title, css="detail-section-title"))
            page.append(card)
            return card

        def add_grid(card, rows):
            grid = Gtk.Grid(column_spacing=20, row_spacing=10)
            for i, (key, value) in enumerate(rows):
                key_label = _label(key, css="detail-meta-label", wrap=True)
                value_label = _label(str(value) if value not in (None, "") else "—", wrap=True)
                value_label.add_css_class("detail-value")
                value_label.set_selectable(True)
                grid.attach(key_label, 0, i, 1, 1)
                grid.attach(value_label, 1, i, 1, 1)
            card.append(grid)

        overview = section(tr("d.overview"))
        add_grid(overview, [
            (tr("d.nation"), nation_display(v["nation"])),
            (tr("d.category"), category_display(v["category"])),
            (tr("d.version"), v["release_version"] or ("—" if v["status"] != "added_to_game" else tr("d.unknown"))),
            (tr("d.first"), " · ".join(x for x in (v["first_seen_date"], v["first_seen_version"]) if x) or "—"),
            (tr("d.changed"), v["status_changed_at"][:16].replace("T", " ")),
            (tr("d.note"), v["note"] or "—"),
        ])

        provenance = section(tr("d.provenance"))
        source_id = v.get("uid") or "—"
        origin_label = tr("src.leaked_suffix").strip(" ·") if v["origin"] == "leaked" else (
            tr("group.unused_assets") if v["origin"] == "unused" else "—")
        add_grid(provenance, [
            (tr("d.source"), src),
            (tr("d.origin"), origin_label),
            (tr("d.record_id"), f'#{v["id"]}'),
            (tr("d.source_id"), source_id),
            (tr("d.tracked"), v["tracked_at"][:16].replace("T", " ")),
            (tr("d.updated"), v["status_changed_at"][:16].replace("T", " ")),
        ])
        if v.get("image_url"):
            source_btn = Gtk.Button(label=tr("d.source_open"))
            source_btn.set_halign(Gtk.Align.START)
            source_btn.add_css_class("flat")
            source_btn.connect("clicked", lambda *_: Gtk.UriLauncher.new(v["image_url"]).launch(self, None, None))
            provenance.append(source_btn)

        api_review = self.store.api_review(vid)
        if api_review:
            review_box = section(tr("api.review_title"))
            review_box.append(_label(tr("api.review_desc"), wrap=True, css="dim-label"))
            review_box.append(_label(api_review["identifier"], wrap=True))
            country = WT_API_COUNTRIES.get(str(api_review.get("country") or "").lower(), api_review.get("country") or "—")
            vehicle_type = api_review.get("vehicle_type") or "—"
            review_box.append(_label(tr("api.country") + ": " + country, css="caption"))
            review_box.append(_label(tr("api.type") + ": " + vehicle_type, css="caption"))
            if api_review["version"]:
                review_box.append(_label(tr("api.version", version=api_review["version"]), css="caption"))
            if api_review["decision"] == "pending":
                review_actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
                accept_btn = Gtk.Button(label=tr("api.confirm"))
                accept_btn.add_css_class("suggested-action")
                accept_btn.connect("clicked", lambda *_: self.decide_api_match(vid, True))
                reject_btn = Gtk.Button(label=tr("api.reject"))
                reject_btn.add_css_class("destructive-action")
                reject_btn.connect("clicked", lambda *_: self.decide_api_match(vid, False))
                review_actions.append(accept_btn)
                review_actions.append(reject_btn)
                review_box.append(review_actions)
            else:
                decision_key = "api.confirmed" if api_review["decision"] == "confirmed" else "api.rejected"
                review_box.append(_label(tr(decision_key), css="caption"))
                undo_btn = Gtk.Button(label=tr("api.undo"))
                undo_btn.set_halign(Gtk.Align.START)
                undo_btn.connect("clicked", lambda *_: self.undo_api_match(vid))
                review_box.append(undo_btn)

        history = section(tr("d.activity"))
        events = self.store.events(vid)
        if events:
            for ev in events:
                line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
                line.add_css_class("detail-timeline")
                line.append(_label(ev["ts"][:16].replace("T", " "), css="caption"))
                desc = _label(event_text(ev["text"]), wrap=True, css="caption")
                desc.set_hexpand(True)
                line.append(desc)
                history.append(line)
        else:
            history.append(_label(tr("d.timeline_empty"), css="dim-label"))

        shots = self.store.images(vid)
        gallery = section(tr("d.screens"))
        if shots:
            flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=4,
                               column_spacing=8, row_spacing=8, homogeneous=True)
            for im in shots:
                flow.append(self._picture(im["path"], 180, 112))
            gallery.append(flow)
        else:
            gallery.append(_label(tr("d.gallery_empty"), css="dim-label"))

        # Actions only for manually managed records.
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        actions.set_margin_top(4)
        if v["source"] == "manual" and v["status"] != "added_to_game":
            b = Gtk.Button(label=tr("btn.mark"))
            b.add_css_class("suggested-action")
            b.connect("clicked", lambda *_: self.mark_in_game(v))
            actions.append(b)
        if v["source"] == "manual":
            b = Gtk.Button(label=tr("btn.edit"))
            b.connect("clicked", lambda *_: self.open_editor(v))
            actions.append(b)
            b = Gtk.Button(label=tr("btn.delete"))
            b.add_css_class("destructive-action")
            b.connect("clicked", lambda *_: self.delete(v))
            actions.append(b)
        if actions.get_first_child() is not None:
            page.append(actions)

        self.detail_scroll.set_child(clamp)
        self.detail_stack.set_visible_child_name("detail")

    def _picture(self, path: str, width: int, height: int):
        """Image scaled to fit width x height; click opens the full-size file."""
        try:
            pix = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, width, height, True)
        except GLib.Error:
            return _label(tr("d.image_unavailable"), css="dim-label")
        pic = Gtk.Picture.new_for_paintable(Gdk.Texture.new_for_pixbuf(pix))
        pic.set_can_shrink(False)
        btn = Gtk.Button()
        btn.add_css_class("flat")
        btn.set_halign(Gtk.Align.START)
        btn.set_child(pic)
        btn.connect("clicked", lambda *_: Gtk.FileLauncher.new(Gio.File.new_for_path(path)).launch(self, None, None))
        return btn

    def fetch_image_async(self, vid: int):
        if vid in self._fetching:
            return
        self._fetching.add(vid)

        def work():
            ok = False
            try:
                ok = cache_vehicle_image(vid)
            except Exception:
                pass
            GLib.idle_add(self._image_ready, vid, ok)

        threading.Thread(target=work, daemon=True).start()

    def _image_ready(self, vid: int, ok: bool):
        self._fetching.discard(vid)
        if not ok:
            self._failed.add(vid)
        if self.selected_id == vid:
            self.show_detail(vid)
        return False

    # -- actions --
    def open_editor(self, vehicle):
        def saved(vid):
            self.reload(select_id=vid)
            self.toast(tr("t.saved"))
        VehicleEditor(self, self.store, vehicle, saved).present()

    def import_file(self):
        dlg = Gtk.FileDialog()
        dlg.set_title(tr("import.title"))
        flt = Gtk.FileFilter()
        flt.set_name(tr("import.filter"))
        flt.add_pattern("*.json")
        fs = Gio.ListStore.new(Gtk.FileFilter)
        fs.append(flt)
        dlg.set_filters(fs)

        def done(d, res):
            try:
                f = d.open_finish(res)
            except GLib.Error:
                return
            try:
                added, skipped = self.store.import_leaks(Path(f.get_path()))
            except Exception as e:
                self.toast(tr("import.fail", err=str(e) or e.__class__.__name__))
                return
            self.reload()
            self.toast(tr("import.done", added=added, skipped=skipped))

        dlg.open(self, None, done)

    def decide_api_match(self, vid: int, accept: bool):
        self.store.decide_api_review(vid, accept)
        self.reload(select_id=vid)
        self.toast(tr("t.marked") if accept else tr("api.reject"))

    def undo_api_match(self, vid: int):
        def ok():
            if self.store.undo_api_review(vid):
                self.reload(select_id=vid)
                self.toast(tr("api.undo"))
        confirm(self, tr("api.undo"), tr("api.undo_desc"), tr("api.undo"), ok)

    def mark_in_game(self, v: dict):
        entry = Gtk.Entry(placeholder_text=tr("c.mark_ph"))

        def ok():
            self.store.mark_in_game(v["id"], entry.get_text().strip())
            self.reload(select_id=v["id"])
            self.toast(tr("t.marked"))
        confirm(self, tr("c.mark"), v["name"], tr("c.mark_ok"), ok, extra=entry)

    def delete(self, v: dict):
        def ok():
            self.store.delete(v["id"])
            self.selected_id = None
            self.reload()
            self.toast(tr("t.deleted"))
        body = tr("c.delete_synced") if v["source"] == "gszabi99" else tr("c.delete_manual")
        confirm(self, tr("c.delete", name=v["name"]), body, tr("c.delete_ok"), ok, destructive=True)

    # -- sync (background thread) --
    def start_sync(self):
        if self.syncing:
            return
        self.syncing = True
        self.sync_btn.set_sensitive(False)
        self.spinner.set_visible(True)
        self.spinner.start()
        threading.Thread(target=self._sync_worker, daemon=True).start()

    def _sync_worker(self):
        err = None
        try:
            run_sync(on_applied=lambda c: GLib.idle_add(self._sync_applied, c))
        except Exception as e:  # network, parsing, safeguard…
            err = str(e) or e.__class__.__name__
        GLib.idle_add(self._sync_done, err)

    def _sync_applied(self, counts):
        self.reload()
        self.toast(tr("sync.ok", counts=format_counts(counts)))
        fresh = counts["new"] + counts.get("feed_new", 0)
        if fresh and self.prev_seen:          # not on the very first sync
            note = Gio.Notification.new(tr("notif.title"))
            note.set_body(tr("notif.body", n=fresh))
            self.app.send_notification("new-leaks", note)
        return False

    def _sync_done(self, err):
        self.syncing = False
        self.sync_btn.set_sensitive(True)
        self.spinner.stop()
        self.spinner.set_visible(False)
        self._failed.clear()
        if err:
            self.toast(tr("sync.fail", err=err))
        elif self.selected_id:
            self.show_detail(self.selected_id)   # images downloaded in the background may have arrived
        return False


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.main_win = None

    def do_activate(self):
        if self.main_win is None:
            self.main_win = LeakWindow(self)
        self.main_win.present()

    def rebuild(self):
        """Rebuild the main window (language change)."""
        old = self.main_win
        self.main_win = LeakWindow(self, auto_sync=False)
        self.main_win.present()
        if old is not None:
            old.destroy()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="WT Leaks Tracker")
    ap.add_argument("--sync", action="store_true", help="sync without the GUI")
    ap.add_argument("--html", metavar="FILE", help="with --sync: parse a local HTML file")
    ap.add_argument("--import", dest="import_file", metavar="FILE", help="import a leaks JSON file and exit")
    ap.add_argument("--no-images", action="store_true", help="with --sync: do not download images")
    ap.add_argument("--publish", metavar="DIR", help="export the community feed (leaks_feed.json + images/) to DIR")
    ap.add_argument("--feed-url", metavar="URL", help="set the community feed URL (empty to disable) and exit")
    ap.add_argument("--lang", choices=list(LANGS), help="set the interface language and exit")
    args = ap.parse_args(argv)
    store = Store()
    set_lang(store.get_setting("language", "en"))
    if args.lang:
        store.set_setting("language", args.lang)
        print(f"Language: {LANGS[args.lang]}")
        return 0
    if args.feed_url is not None:
        store.set_setting("feed_url", args.feed_url.strip())
        print(f"Feed URL: {args.feed_url.strip() or '(disabled)'}")
        return 0
    if args.publish:
        print(tr("t.exported", n=store.export_feed(Path(args.publish)), path=args.publish))
        return 0
    if args.import_file:
        try:
            added, skipped = store.import_leaks(Path(args.import_file))
        except Exception as e:
            print(tr("import.fail", err=e), file=sys.stderr)
            return 1
        print(tr("import.done", added=added, skipped=skipped))
        return 0
    if args.sync:
        html = Path(args.html).read_text(encoding="utf-8") if args.html else None
        try:
            print(tr("sync.ok", counts=format_counts(run_sync(html, download=not args.no_images))))
        except (SyncError, requests.RequestException) as e:
            print(tr("sync.fail", err=e), file=sys.stderr)
            return 1
        return 0
    if not HAVE_GTK:
        print("GTK4 / libadwaita / python-gobject not found.\n"
              "Install: sudo pacman -S gtk4 libadwaita python-gobject", file=sys.stderr)
        return 1
    return App().run(sys.argv[:1])


if __name__ == "__main__":
    sys.exit(main())
