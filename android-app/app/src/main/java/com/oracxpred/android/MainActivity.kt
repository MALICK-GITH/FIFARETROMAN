package com.oracxpred.android

import android.Manifest
import android.animation.ValueAnimator
import androidx.activity.ComponentActivity
import androidx.activity.OnBackPressedCallback
import android.app.AlertDialog
import android.app.Dialog
import android.content.Context
import android.content.pm.PackageInfo
import android.content.pm.PackageManager
import android.content.res.Configuration
import android.graphics.Color
import android.graphics.Typeface
import android.os.Bundle
import android.content.Intent
import android.content.ContentValues
import android.content.ContentUris
import android.net.Uri
import android.os.Handler
import android.os.Looper
import android.os.Build
import android.provider.MediaStore
import android.provider.Settings
import android.text.Editable
import android.text.TextWatcher
import android.util.Base64
import android.util.LruCache
import android.view.GestureDetector
import android.view.Gravity
import android.view.MotionEvent
import android.view.ScaleGestureDetector
import android.view.View
import android.view.ViewConfiguration
import android.view.ViewGroup
import android.view.WindowManager
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.view.ViewOutlineProvider
import android.view.animation.AccelerateDecelerateInterpolator
import android.view.animation.DecelerateInterpolator
import android.view.animation.OvershootInterpolator
import android.widget.*
import androidx.core.content.FileProvider
import android.webkit.CookieManager as WebCookieManager
import android.webkit.WebChromeClient
import android.webkit.WebView
import android.webkit.WebViewClient
import android.webkit.ValueCallback
import android.webkit.WebView as AndroidWebView
import android.graphics.BitmapFactory
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.ColorFilter
import android.graphics.Outline
import android.graphics.Paint
import android.graphics.Path
import android.graphics.PixelFormat
import android.graphics.RectF
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.ColorDrawable
import android.graphics.drawable.Drawable
import java.io.File
import java.io.FileOutputStream
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.net.CookieHandler
import java.net.CookieManager
import java.net.CookiePolicy
import java.net.HttpCookie
import java.net.HttpURLConnection
import java.io.ByteArrayInputStream
import java.net.URL
import java.net.URLDecoder
import java.net.URLEncoder
import java.net.ConnectException
import java.net.SocketTimeoutException
import java.net.UnknownHostException
import java.nio.charset.StandardCharsets
import java.security.KeyStore
import java.security.MessageDigest
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import javax.net.ssl.SSLException

internal const val SERVER_ORIGIN = "https://fifaretrone.onrender.com"
private const val REQUEST_EXPORT = 4817
private const val REQUEST_PROFILE_IMAGE = 4818
private const val MAX_PROFILE_PHOTO_BYTES = 5 * 1024 * 1024
private val PROFILE_PHOTO_MIMES = setOf("image/jpeg", "image/png", "image/gif", "image/webp")
private const val REQUEST_PDF_EXPORT = 4819
private const val REQUEST_WEB_FILE_PICKER = 4820
private const val REQUEST_NOTIFICATIONS = 4821
private const val REQUEST_SAVE_GALLERY = 4822
// L'essai gratuit est la même promesse sur cinq écrans : une seule phrase par
// écran, à un seul endroit, pour qu'un reformulage n'en oublie plus un.
private const val TRIAL_FEED_TITLE = "🎁 Votre prédiction d’essai gratuite est disponible"
private const val TRIAL_FEED_HINT = "Touchez pour analyser le premier match du flux : cette prédiction vous est offerte, une seule fois, sans paiement."
private const val TRIAL_PROFILE_NOTE = "🎁 Essai gratuit disponible · utilisez-le depuis le bandeau de l’accueil"
private const val TRIAL_LOGIN_NOTE = "🎁 Chaque nouveau compte reçoit 1 prédiction d’essai gratuite, utilisable sur le match de votre choix."
private const val TRIAL_REGISTER_NOTE = "🎁 1 prédiction d’essai incluse. Après l’inscription, touchez le bandeau de l’accueil et confirmez : votre première prédiction est offerte, sans paiement."
private const val TRIAL_BALANCE_LABEL = "Essai gratuit disponible · 1 prédiction"
private const val UPDATE_SNOOZE_MS = 3L * 24 * 60 * 60 * 1000
// Chaque démarrage vérifie la version, puis au plus toutes les 30 min au
// retour au premier plan ; un échec réseau est retenté sans harceler le serveur.
private const val UPDATE_CHECK_INTERVAL_MS = 30L * 60 * 1000
private const val UPDATE_RETRY_INTERVAL_MS = 3L * 60 * 1000
private const val REQUEST_INSTALL_UPDATE = 4823
private const val UPDATE_PREFS = "app_update"
private const val UPDATE_DIRECTORY = "updates"
private const val STATE_UPDATE_VERSION = "update_version"
private const val STATE_UPDATE_CODE = "update_code"
private const val STATE_UPDATE_URL = "update_url"
private const val STATE_UPDATE_SHA = "update_sha"
private const val STATE_UPDATE_SIZE = "update_size"
// Binaire servi directement par le site ; la page /telecharger est de l'HTML.
private const val APK_DOWNLOAD_PATH = "/telecharger/oracxpred.apk"
// Fraîcheur des réponses gardées en mémoire : assez courte pour rester juste,
// assez longue pour absorber les allers-retours entre écrans.
private const val FEED_CACHE_MS = 45_000L
// Dernière liste connue conservée sur le téléphone : au lancement, les matchs
// s'affichent tout de suite (marqués « flux en cache ») pendant que la version
// fraîche arrive. Au-delà de cette limite, elle n'est plus assez crédible.
private const val FEED_DISK_CACHE_MS = 12 * 60 * 60 * 1000L
private const val FEED_DISK_CACHE_FILE = "feed_cache.json"
// Taille d'un lot de matchs : le flux s'allonge au fil du défilement, sans
// bouton de pagination visible.
private const val FEED_PAGE_SIZE = 20
// Distance au bas de la liste sous laquelle le lot suivant est ajouté, pour
// qu'il soit déjà là quand l'utilisateur arrive en fin de liste.
private const val FEED_PRELOAD_DP = 320
// Rafraîchissement silencieux du flux tant que l'utilisateur regarde la
// première page sans filtre : un re-rendu invisible puisqu'il est en haut.
private const val FEED_AUTO_REFRESH_MS = 60_000L
// Signe de vie envoyé tant que l'app est au premier plan : le serveur en déduit
// le temps réellement passé dans l'application (pauses > 2 min non comptées).
private const val PRESENCE_PULSE_MS = 60_000L
// Part du tirage au-delà de laquelle relâcher déclenche l'actualisation
// (soit ~43 dp de doigt : un geste court et franc).
private const val PULL_TRIGGER_FRACTION = 0.45f
// Statuts réellement produits par matchStatus(), dans l'ordre du panneau.
private val FEED_STATUSES = listOf("Tous les statuts", "En direct", "À venir", "Terminés")
private const val ACCOUNT_CACHE_MS = 15_000L
private const val PROFILE_CACHE_MS = 60_000L
private const val MATCH_PAGE_CACHE_MS = 30_000L
private const val THEME_PREFS = "oracxpred_settings"
private const val THEME_MODE_KEY = "theme_mode"
private const val THEME_MODE_SYSTEM = "system"
private const val THEME_MODE_LIGHT = "light"
private const val THEME_MODE_DARK = "dark"
private const val THEME_MODE_MARS = "mars"
private const val THEME_MODE_AURORA = "aurora"
private const val THEME_MODE_IVORY = "ivory"
private const val THEME_MODE_SLATE = "slate"
private const val THEME_MODE_FOREST = "forest"
private const val THEME_MODE_GRAPHITE = "graphite"
// Accents inspirés du sélecteur d'apparence de la référence web. Ils ne
// reprennent ni son nom ni ses éléments de marque : seules les palettes de
// couleur complètent les thèmes ORACXPRED existants.
private const val THEME_MODE_ACCENT_APP = "accent_app"
private const val THEME_MODE_ACCENT_CYAN = "accent_cyan"
private const val THEME_MODE_ACCENT_CARMIN = "accent_carmin"
private const val THEME_MODE_ACCENT_ROI = "accent_roi"
private const val THEME_MODE_ACCENT_VIOLET = "accent_violet"
private const val THEME_MODE_ACCENT_EMERAUDE = "accent_emeraude"
private const val THEME_MODE_ACCENT_CIEL = "accent_ciel"
private const val THEME_MODE_ACCENT_ORANGE = "accent_orange"
private const val THEME_MODE_ACCENT_OR = "accent_or"
private const val THEME_MODE_ACCENT_ROSE = "accent_rose"
// « Nova » : nuit spatiale, cyan électrique et violet. Apparence par défaut.
private const val THEME_MODE_NOVA = "nova"
// « Oracle » : palette Nova et nouvelle disposition (orbe central, matchs en
// orbite, ligne du temps). Option de Profil → Apparence, jamais par défaut.
private const val THEME_MODE_ORACLE = "oracle"
private const val THEME_MODE_NEXUS = "nexus"
// Même scène que Nexus, sur parchemin : or foncé, teal profond, encre brune.
private const val THEME_MODE_NEXUS_IVORY = "nexus_ivory"
private const val THEME_MODE_COMPOSE_REAL = "compose_real"
private const val NEXUS_ONBOARDING_KEY = "nexus_onboarding_v1"
private const val ORACLE_SELECTION_KEY = "oracle_selected_id"
private const val ORACLE_REFRESH_MS = 60_000L
private const val TUTORIAL_DONE_KEY = "tutorial_done"
private const val TUTORIAL_STEP_KEY = "tutorial_step"
// Compte dont la progression est suivie : un même téléphone peut servir
// plusieurs comptes, chacun garde donc son propre état de visite.
private const val TUTORIAL_ACCOUNT_KEY = "tutorial_account"
private const val EXTRA_REOPEN_SCREEN = "com.oracxpred.android.REOPEN_SCREEN"
// Neuf palettes ORACXPRED : la variante claire alignée sur le site, la
// variante sombre pour l'usage nocturne, deux thèmes colorés — Mars et
// Aurores boréales — quatre familles ajoutées : Ivoire et Ardoise côté
// clair, Forêt et Graphite côté sombre — puis Nova, la nuit spatiale
// cyan/violet devenue l'apparence par défaut. Les noms historiques sont conservés
// (WHITE porte le texte principal, NAVY le fond) pour que les usages existants
// suivent le thème sans être réécrits.
private data class Palette(
    val background: Int,
    val panel: Int,
    val accent: Int,
    val muted: Int,
    val text: Int,
    val border: Int,
    val field: Int,
    val softAccent: Int,
    val accentDark: Int,
    val gradientStart: Int,
    val gradientEnd: Int,
    val hint: Int,
    val success: Int,
    val warn: Int,
    val danger: Int,
    val liveBg: Int,
    val liveText: Int,
    val neutralPillBg: Int,
    val neutralPillText: Int,
    val accentPillText: Int,
    val dangerSurface: Int,
    val dangerBorder: Int,
    val ownBubble: Int,
    val ownBubbleBorder: Int,
    val disabled: Int,
    // Couleurs propres aux deux camps, distinctes de l'accent d'action pour
    // que le radar, les buts attendus et les barres 1X2 restent lisibles dans
    // les thèmes colorés (Mars, Aurores boréales).
    val homeSide: Int,
    val awaySide: Int,
    val drawSide: Int,
    // Texte et icônes posés sur un dégradé d'action : blanc sur les thèmes
    // sombres classiques, foncé sur les thèmes clairs en luminance (Aurora).
    val onGradient: Int,
)

private val LIGHT_PALETTE = Palette(
    background = Color.rgb(244, 245, 250),     // #F4F5FA
    panel = Color.rgb(255, 255, 255),
    accent = Color.rgb(91, 100, 216),          // #5B64D8
    muted = Color.rgb(92, 102, 122),           // #5C667A
    text = Color.rgb(39, 49, 73),              // #273149
    border = Color.rgb(229, 232, 241),         // #E5E8F1
    field = Color.rgb(250, 251, 254),          // #FAFBFE
    softAccent = Color.rgb(240, 241, 255),
    accentDark = Color.rgb(89, 101, 199),
    gradientStart = Color.rgb(102, 126, 234),
    gradientEnd = Color.rgb(118, 75, 162),
    hint = Color.rgb(110, 120, 140),
    success = Color.rgb(21, 128, 92),
    warn = Color.rgb(138, 90, 18),
    danger = Color.rgb(184, 62, 73),
    liveBg = Color.rgb(255, 241, 237),
    liveText = Color.rgb(168, 67, 47),
    neutralPillBg = Color.rgb(238, 240, 245),
    neutralPillText = Color.rgb(98, 108, 128),
    accentPillText = Color.rgb(98, 84, 181),
    dangerSurface = Color.rgb(255, 242, 243),
    dangerBorder = Color.rgb(246, 205, 210),
    ownBubble = Color.rgb(238, 240, 255),
    ownBubbleBorder = Color.rgb(220, 223, 247),
    disabled = Color.rgb(226, 229, 239),
    homeSide = Color.rgb(184, 62, 73),
    awaySide = Color.rgb(91, 100, 216),
    drawSide = Color.rgb(138, 90, 18),
    onGradient = Color.WHITE,
)

private val DARK_PALETTE = Palette(
    background = Color.rgb(11, 15, 26),       // #0B0F1A
    panel = Color.rgb(23, 28, 44),             // #171C2C
    accent = Color.rgb(123, 133, 240),         // #7B85F0
    muted = Color.rgb(154, 165, 190),          // #9AA5BE
    text = Color.rgb(232, 236, 246),           // #E8ECF6
    border = Color.rgb(38, 45, 66),            // #262D42
    field = Color.rgb(29, 35, 52),             // #1D2334
    softAccent = Color.rgb(35, 32, 60),
    accentDark = Color.rgb(150, 158, 245),
    gradientStart = Color.rgb(108, 124, 236),
    gradientEnd = Color.rgb(138, 104, 196),
    hint = Color.rgb(122, 135, 163),
    success = Color.rgb(61, 214, 140),
    warn = Color.rgb(226, 180, 92),
    danger = Color.rgb(255, 124, 136),
    liveBg = Color.rgb(52, 28, 30),
    liveText = Color.rgb(255, 143, 122),
    neutralPillBg = Color.rgb(38, 45, 66),
    neutralPillText = Color.rgb(170, 180, 200),
    accentPillText = Color.rgb(176, 168, 248),
    dangerSurface = Color.rgb(48, 26, 30),
    dangerBorder = Color.rgb(86, 44, 50),
    ownBubble = Color.rgb(37, 36, 68),
    ownBubbleBorder = Color.rgb(60, 58, 104),
    disabled = Color.rgb(45, 52, 70),
    homeSide = Color.rgb(255, 124, 136),
    awaySide = Color.rgb(123, 133, 240),
    drawSide = Color.rgb(226, 180, 92),
    onGradient = Color.WHITE,
)

// « Mars » : nuit poussiéreuse, sable et rouille. Le fond reste sombre pour
// la lecture nocturne ; l'action prend l'orange rouille, le domicile la
// brique, l'extérieur le sable clair, le nul la craie.
private val MARS_PALETTE = Palette(
    background = Color.rgb(20, 10, 7),          // #140A07
    panel = Color.rgb(31, 16, 11),              // #1F100B
    accent = Color.rgb(224, 103, 63),           // #E0673F
    muted = Color.rgb(185, 154, 141),           // #B99A8D
    text = Color.rgb(248, 234, 226),            // #F8EAE2
    border = Color.rgb(61, 36, 27),             // #3D241B
    field = Color.rgb(24, 12, 8),               // #180C08
    softAccent = Color.rgb(44, 22, 16),
    accentDark = Color.rgb(217, 117, 76),
    gradientStart = Color.rgb(224, 103, 63),
    gradientEnd = Color.rgb(163, 58, 43),
    hint = Color.rgb(158, 127, 115),
    success = Color.rgb(79, 191, 143),
    warn = Color.rgb(230, 180, 94),
    danger = Color.rgb(229, 72, 77),
    liveBg = Color.rgb(59, 21, 16),
    liveText = Color.rgb(255, 155, 125),
    neutralPillBg = Color.rgb(43, 24, 18),
    neutralPillText = Color.rgb(195, 168, 156),
    accentPillText = Color.rgb(245, 165, 123),
    dangerSurface = Color.rgb(51, 17, 17),
    dangerBorder = Color.rgb(92, 36, 36),
    ownBubble = Color.rgb(43, 22, 17),
    ownBubbleBorder = Color.rgb(71, 37, 29),
    disabled = Color.rgb(52, 34, 28),
    homeSide = Color.rgb(199, 70, 63),          // brique
    awaySide = Color.rgb(240, 181, 106),        // sable
    drawSide = Color.rgb(232, 214, 180),        // craie
    onGradient = Color.WHITE,
)

// « Aurores boréales » : ciel polaire, cyan glacé et violet. Le vert de
// l'avantage reste réservé au gain ; les deux camps prennent le rose et le
// violet, comme les voiles d'aurore.
private val AURORA_PALETTE = Palette(
    background = Color.rgb(4, 16, 25),          // #041019
    panel = Color.rgb(10, 31, 43),              // #0A1F2B
    accent = Color.rgb(73, 214, 232),           // #49D6E8
    muted = Color.rgb(143, 180, 193),           // #8FB4C1
    text = Color.rgb(233, 248, 251),            // #E9F8FB
    border = Color.rgb(18, 51, 63),             // #12333F
    field = Color.rgb(6, 24, 33),               // #061821
    softAccent = Color.rgb(10, 42, 52),
    accentDark = Color.rgb(122, 230, 242),
    gradientStart = Color.rgb(43, 217, 168),
    gradientEnd = Color.rgb(140, 123, 245),
    hint = Color.rgb(113, 150, 164),
    success = Color.rgb(61, 214, 140),
    warn = Color.rgb(240, 195, 106),
    danger = Color.rgb(255, 122, 138),
    liveBg = Color.rgb(42, 16, 32),
    liveText = Color.rgb(255, 159, 180),
    neutralPillBg = Color.rgb(16, 42, 53),
    neutralPillText = Color.rgb(166, 198, 208),
    accentPillText = Color.rgb(140, 234, 245),
    dangerSurface = Color.rgb(37, 15, 23),
    dangerBorder = Color.rgb(78, 36, 52),
    ownBubble = Color.rgb(11, 40, 54),
    ownBubbleBorder = Color.rgb(22, 65, 84),
    disabled = Color.rgb(20, 49, 60),
    homeSide = Color.rgb(255, 122, 154),       // rose d'aurore
    awaySide = Color.rgb(155, 140, 255),       // violet polaire
    drawSide = Color.rgb(240, 195, 106),       // ambre
    onGradient = Color.rgb(4, 22, 28),         // encre polaire sur cyan
)

// « Ivoire » : papier chaud et encre verte. L'accent reste profond et
// désaturé pour que le vert du gain garde son éclat ; les deux camps prennent
// la brique et le bleu ardoise, le nul l'ocre.
private val IVORY_PALETTE = Palette(
    background = Color.rgb(244, 236, 220),     // #F4ECDC
    panel = Color.rgb(251, 246, 234),          // #FBF6EA
    accent = Color.rgb(31, 92, 85),            // #1F5C55
    muted = Color.rgb(107, 97, 82),            // #6B6152
    text = Color.rgb(43, 36, 26),              // #2B241A
    border = Color.rgb(227, 214, 190),         // #E3D6BE
    field = Color.rgb(241, 231, 212),          // #F1E7D4
    softAccent = Color.rgb(237, 226, 206),
    accentDark = Color.rgb(23, 69, 63),        // #17453F
    gradientStart = Color.rgb(42, 110, 100),   // #2A6E64
    gradientEnd = Color.rgb(23, 69, 63),       // #17453F
    hint = Color.rgb(116, 106, 87),            // #746A57
    success = Color.rgb(46, 125, 91),
    warn = Color.rgb(138, 106, 22),
    danger = Color.rgb(176, 58, 64),
    liveBg = Color.rgb(251, 239, 230),
    liveText = Color.rgb(168, 85, 42),
    neutralPillBg = Color.rgb(234, 225, 208),
    neutralPillText = Color.rgb(107, 97, 82),
    accentPillText = Color.rgb(31, 92, 85),
    dangerSurface = Color.rgb(251, 239, 238),
    dangerBorder = Color.rgb(235, 201, 198),
    ownBubble = Color.rgb(227, 239, 234),
    ownBubbleBorder = Color.rgb(207, 224, 216),
    disabled = Color.rgb(227, 219, 203),
    homeSide = Color.rgb(156, 59, 46),         // brique
    awaySide = Color.rgb(63, 93, 138),         // bleu ardoise
    drawSide = Color.rgb(138, 106, 22),        // ocre
    onGradient = Color.WHITE,
)

// « Ardoise » : gris bleuté administratif. Le plus sobre des thèmes clairs ;
// l'action est un gris profond, les camps prennent bordeaux, bleu et ocre.
private val SLATE_PALETTE = Palette(
    background = Color.rgb(242, 243, 246),     // #F2F3F6
    panel = Color.rgb(255, 255, 255),
    accent = Color.rgb(62, 76, 94),            // #3E4C5E
    muted = Color.rgb(94, 103, 119),           // #5E6777
    text = Color.rgb(30, 36, 48),              // #1E2430
    border = Color.rgb(221, 225, 232),         // #DDE1E8
    field = Color.rgb(236, 238, 243),          // #ECEEF3
    softAccent = Color.rgb(230, 234, 240),
    accentDark = Color.rgb(42, 53, 67),        // #2A3543
    gradientStart = Color.rgb(91, 107, 130),   // #5B6B82
    gradientEnd = Color.rgb(44, 54, 68),       // #2C3644
    hint = Color.rgb(99, 110, 134),            // #636E86
    success = Color.rgb(47, 125, 87),
    warn = Color.rgb(169, 123, 18),
    danger = Color.rgb(192, 57, 43),
    liveBg = Color.rgb(251, 239, 233),
    liveText = Color.rgb(156, 82, 38),         // #9C5226
    neutralPillBg = Color.rgb(230, 233, 239),
    neutralPillText = Color.rgb(94, 103, 119),
    accentPillText = Color.rgb(62, 76, 94),
    dangerSurface = Color.rgb(252, 238, 236),
    dangerBorder = Color.rgb(235, 203, 198),
    ownBubble = Color.rgb(231, 236, 242),
    ownBubbleBorder = Color.rgb(210, 220, 231),
    disabled = Color.rgb(225, 229, 236),
    homeSide = Color.rgb(140, 58, 68),         // bordeaux
    awaySide = Color.rgb(62, 92, 120),         // bleu ardoise
    drawSide = Color.rgb(122, 100, 20),        // ocre
    onGradient = Color.WHITE,
)

// « Forêt » : sous-bois et cuivre. Fond vert très sombre, action cuivre clair
// sur laquelle le texte passe en encre foncée ; les camps prennent la rouille,
// le bleu canopée et la crème.
private val FOREST_PALETTE = Palette(
    background = Color.rgb(11, 18, 13),        // #0B120D
    panel = Color.rgb(19, 29, 22),             // #131D16
    accent = Color.rgb(217, 161, 94),          // #D9A15E
    muted = Color.rgb(148, 167, 154),          // #94A79A
    text = Color.rgb(234, 242, 232),           // #EAF2E8
    border = Color.rgb(34, 51, 42),            // #22332A
    field = Color.rgb(16, 26, 19),             // #101A13
    softAccent = Color.rgb(26, 42, 32),
    accentDark = Color.rgb(231, 182, 120),     // #E7B678
    gradientStart = Color.rgb(42, 97, 70),     // #2A6146
    gradientEnd = Color.rgb(18, 33, 26),       // #12211A
    hint = Color.rgb(127, 149, 133),
    success = Color.rgb(79, 191, 138),
    warn = Color.rgb(226, 180, 92),
    danger = Color.rgb(255, 124, 136),
    liveBg = Color.rgb(58, 36, 22),
    liveText = Color.rgb(255, 164, 126),
    neutralPillBg = Color.rgb(30, 44, 35),
    neutralPillText = Color.rgb(169, 188, 174),
    accentPillText = Color.rgb(231, 182, 120),
    dangerSurface = Color.rgb(51, 25, 27),
    dangerBorder = Color.rgb(92, 46, 50),
    ownBubble = Color.rgb(23, 38, 29),
    ownBubbleBorder = Color.rgb(42, 68, 51),
    disabled = Color.rgb(38, 54, 43),
    homeSide = Color.rgb(201, 106, 74),        // rouille
    awaySide = Color.rgb(143, 182, 217),       // bleu canopée
    drawSide = Color.rgb(232, 214, 180),       // crème
    onGradient = Color.rgb(242, 251, 244),
)

// « Graphite » : monochrome. L'accent est quasi blanc, donc les liens et les
// sélections s'éclairent au lieu de se colorer ; les camps gardent seuls le
// rose, la perle et le laiton pour rester distinguables.
private val GRAPHITE_PALETTE = Palette(
    background = Color.rgb(13, 14, 16),        // #0D0E10
    panel = Color.rgb(22, 24, 27),             // #16181B
    accent = Color.rgb(233, 237, 242),         // #E9EDF2
    muted = Color.rgb(154, 161, 172),          // #9AA1AC
    text = Color.rgb(242, 244, 247),           // #F2F4F7
    border = Color.rgb(38, 42, 48),            // #262A30
    field = Color.rgb(18, 20, 23),             // #121417
    softAccent = Color.rgb(31, 34, 39),
    accentDark = Color.rgb(255, 255, 255),
    gradientStart = Color.rgb(60, 66, 75),     // #3C424B
    gradientEnd = Color.rgb(26, 29, 34),       // #1A1D22
    hint = Color.rgb(133, 140, 151),
    success = Color.rgb(91, 214, 160),
    warn = Color.rgb(226, 180, 92),
    danger = Color.rgb(255, 122, 136),
    liveBg = Color.rgb(51, 32, 34),
    liveText = Color.rgb(255, 154, 130),
    neutralPillBg = Color.rgb(35, 38, 44),
    neutralPillText = Color.rgb(174, 180, 190),
    accentPillText = Color.rgb(233, 237, 242),
    dangerSurface = Color.rgb(46, 26, 29),
    dangerBorder = Color.rgb(86, 49, 54),
    ownBubble = Color.rgb(32, 36, 42),
    ownBubbleBorder = Color.rgb(52, 58, 67),
    disabled = Color.rgb(42, 46, 53),
    homeSide = Color.rgb(255, 122, 136),       // rose
    awaySide = Color.rgb(154, 167, 184),       // perle
    drawSide = Color.rgb(226, 180, 92),        // laiton
    onGradient = Color.WHITE,
)

// « Nova » : nuit spatiale. Le fond tombe presque au noir, les panneaux
// restent légèrement bleutés, l'action prend le cyan électrique et le
// dégradé cyan → violet. L'encre du dégradé est foncée : le texte reste
// lisible sur les deux extrémités.
private val NOVA_PALETTE = Palette(
    background = Color.rgb(5, 7, 15),          // #05070F
    panel = Color.rgb(12, 20, 36),             // #0C1424
    accent = Color.rgb(79, 227, 255),          // #4FE3FF
    muted = Color.rgb(147, 167, 201),          // #93A7C9
    text = Color.rgb(236, 243, 255),           // #ECF3FF
    border = Color.rgb(27, 42, 69),            // #1B2A45
    field = Color.rgb(8, 16, 31),              // #08101F
    softAccent = Color.rgb(16, 28, 51),        // #101C33
    accentDark = Color.rgb(134, 238, 255),     // #86EEFF
    gradientStart = Color.rgb(31, 216, 240),   // #1FD8F0
    gradientEnd = Color.rgb(139, 92, 246),     // #8B5CF6 (encre 4,5:1)
    hint = Color.rgb(124, 144, 180),           // #7C90B4
    success = Color.rgb(52, 227, 155),         // #34E39B
    warn = Color.rgb(255, 193, 92),            // #FFC15C
    danger = Color.rgb(255, 117, 151),         // #FF7597
    liveBg = Color.rgb(42, 15, 46),            // #2A0F2E
    liveText = Color.rgb(245, 163, 255),       // #F5A3FF
    neutralPillBg = Color.rgb(18, 29, 51),     // #121D33
    neutralPillText = Color.rgb(169, 188, 217),// #A9BCD9
    accentPillText = Color.rgb(143, 239, 255), // #8FEFFF
    dangerSurface = Color.rgb(42, 15, 28),     // #2A0F1C
    dangerBorder = Color.rgb(92, 35, 64),      // #5C2340
    ownBubble = Color.rgb(12, 27, 51),         // #0C1B33
    ownBubbleBorder = Color.rgb(30, 58, 99),   // #1E3A63
    disabled = Color.rgb(27, 36, 56),          // #1B2438
    homeSide = Color.rgb(255, 117, 151),       // rose néon
    awaySide = Color.rgb(111, 224, 255),       // cyan
    drawSide = Color.rgb(255, 193, 92),        // ambre
    onGradient = Color.rgb(6, 16, 24),         // encre sur dégradé
)

// « Nexus » : obsidienne, or et teal. Même famille de nuit que Nova, avec
// un dégradé or → teal pour le prisme et les actions.
private val NEXUS_PALETTE = Palette(
    background = Color.rgb(7, 6, 12),
    panel = Color.rgb(18, 16, 28),
    accent = Color.rgb(232, 197, 107),
    muted = Color.rgb(168, 158, 140),
    text = Color.rgb(247, 242, 230),
    border = Color.rgb(46, 40, 62),
    field = Color.rgb(10, 9, 16),
    softAccent = Color.rgb(28, 24, 40),
    accentDark = Color.rgb(244, 220, 150),
    gradientStart = Color.rgb(232, 197, 107),
    gradientEnd = Color.rgb(46, 230, 199),
    hint = Color.rgb(138, 128, 112),
    success = Color.rgb(62, 224, 168),
    warn = Color.rgb(255, 186, 92),
    danger = Color.rgb(255, 107, 138),
    liveBg = Color.rgb(48, 16, 28),
    liveText = Color.rgb(255, 154, 176),
    neutralPillBg = Color.rgb(28, 24, 38),
    neutralPillText = Color.rgb(190, 180, 164),
    accentPillText = Color.rgb(255, 228, 160),
    dangerSurface = Color.rgb(42, 16, 24),
    dangerBorder = Color.rgb(92, 36, 52),
    ownBubble = Color.rgb(24, 28, 32),
    ownBubbleBorder = Color.rgb(46, 70, 68),
    disabled = Color.rgb(32, 28, 40),
    homeSide = Color.rgb(255, 138, 154),
    awaySide = Color.rgb(94, 232, 208),
    drawSide = Color.rgb(232, 197, 107),
    onGradient = Color.rgb(18, 14, 8),
)

// « Nexus Ivoire » : la même scène, posée sur du parchemin. L'or s'assombrit
// pour rester lisible sur clair, le teal devient profond, et l'encre brune
// remplace le blanc. Aucune inversion automatique : les contrastes sont
// choisis à la main.
private val NEXUS_IVORY_PALETTE = Palette(
    background = Color.rgb(244, 239, 227),
    panel = Color.rgb(255, 251, 241),
    accent = Color.rgb(154, 123, 46),
    muted = Color.rgb(110, 100, 85),
    text = Color.rgb(26, 23, 18),
    border = Color.rgb(220, 209, 187),
    field = Color.rgb(239, 231, 214),
    softAccent = Color.rgb(231, 220, 198),
    accentDark = Color.rgb(122, 95, 34),
    gradientStart = Color.rgb(154, 123, 46),
    gradientEnd = Color.rgb(15, 127, 112),
    hint = Color.rgb(139, 127, 107),
    success = Color.rgb(15, 127, 112),
    warn = Color.rgb(181, 115, 26),
    danger = Color.rgb(176, 58, 78),
    liveBg = Color.rgb(243, 225, 226),
    liveText = Color.rgb(15, 127, 112),
    neutralPillBg = Color.rgb(237, 228, 210),
    neutralPillText = Color.rgb(95, 86, 72),
    accentPillText = Color.rgb(122, 95, 34),
    dangerSurface = Color.rgb(247, 228, 229),
    dangerBorder = Color.rgb(226, 185, 190),
    ownBubble = Color.rgb(237, 241, 234),
    ownBubbleBorder = Color.rgb(191, 212, 200),
    disabled = Color.rgb(228, 218, 200),
    homeSide = Color.rgb(176, 58, 78),
    awaySide = Color.rgb(15, 127, 112),
    drawSide = Color.rgb(154, 123, 46),
    onGradient = Color.rgb(255, 253, 247),
)

/**
 * Décline Nova avec un accent unique, comme le sélecteur de couleurs du site.
 * Les surfaces et les contrastes restent inchangés, afin que les listes de
 * matchs, statuts et alertes demeurent lisibles quelle que soit la couleur.
 */
private fun novaAccentPalette(color: String, onGradient: Int = Color.WHITE): Palette {
    val accent = Color.parseColor(color)
    return NOVA_PALETTE.copy(
        accent = accent,
        accentDark = accent,
        gradientStart = accent,
        gradientEnd = accent,
        softAccent = Color.argb(58, Color.red(accent), Color.green(accent), Color.blue(accent)),
        accentPillText = accent,
        ownBubble = Color.argb(86, Color.red(accent), Color.green(accent), Color.blue(accent)),
        ownBubbleBorder = Color.argb(132, Color.red(accent), Color.green(accent), Color.blue(accent)),
        onGradient = onGradient,
    )
}

private val ACCENT_APP_PALETTE = novaAccentPalette("#E11D3A")
private val ACCENT_CYAN_PALETTE = novaAccentPalette("#1DB5CC", Color.rgb(15, 42, 48))
private val ACCENT_CARMIN_PALETTE = novaAccentPalette("#C1122C")
private val ACCENT_ROI_PALETTE = novaAccentPalette("#1D3FBF")
private val ACCENT_VIOLET_PALETTE = novaAccentPalette("#7B2FF7")
private val ACCENT_EMERAUDE_PALETTE = novaAccentPalette("#0FA968", Color.rgb(4, 21, 13))
private val ACCENT_CIEL_PALETTE = novaAccentPalette("#3EC7F5", Color.rgb(3, 32, 43))
private val ACCENT_ORANGE_PALETTE = novaAccentPalette("#E2610F")
private val ACCENT_OR_PALETTE = novaAccentPalette("#E3B23C", Color.rgb(36, 26, 2))
private val ACCENT_ROSE_PALETTE = novaAccentPalette("#F08FB4", Color.rgb(42, 13, 24))

@Volatile private var palette = LIGHT_PALETTE

// Signature « Nova » : libellés condensés, liseré lumineux sous l'en-tête
// et pastille d'onglet en dégradé. Les autres apparences gardent leur
// typographie et leurs surfaces actuelles.
@Volatile private var novaUi = false

// Disposition « Oracle » : accueil en orbite. « Nexus » reprend le même
// parcours (génération, lecture, ligne du temps) avec le prisme.
@Volatile private var oracleUi = false
@Volatile private var nexusUi = false
private val hubUi: Boolean get() = oracleUi || nexusUi

// Disposition Compose strictement réservée au flux de football réel.
@Volatile private var composeRealUi = false

private val NAVY: Int get() = palette.background
private val PANEL: Int get() = palette.panel
private val LIME: Int get() = palette.accent
private val MUTED: Int get() = palette.muted
private val WHITE: Int get() = palette.text
private val LINE: Int get() = palette.border
private val SOFT: Int get() = palette.field
private val SOFT_PURPLE: Int get() = palette.softAccent
private val ACCENT_DARK: Int get() = palette.accentDark
private val GRADIENT_START: Int get() = palette.gradientStart
private val GRADIENT_END: Int get() = palette.gradientEnd
private val INPUT_HINT: Int get() = palette.hint
private val SUCCESS: Int get() = palette.success
private val WARN: Int get() = palette.warn
private val DANGER: Int get() = palette.danger
private val HOME_SIDE: Int get() = palette.homeSide
private val AWAY_SIDE: Int get() = palette.awaySide
private val DRAW_SIDE: Int get() = palette.drawSide
private val LIVE_BG: Int get() = palette.liveBg
private val LIVE_TEXT: Int get() = palette.liveText
// Signature des deux mondes : lime pour le football réel, violet pour le FIFA
// virtuel. Elle ne sert qu'au filet de la carte et à la pastille, jamais à
// redessiner la carte elle-même.
private val REAL_ACCENT: Int get() = Color.rgb(142, 224, 74)
private val REAL_INK: Int get() = Color.rgb(31, 52, 14)
private val VIRTUAL_ACCENT: Int get() = Color.rgb(139, 108, 245)
private val VIRTUAL_INK: Int get() = Color.WHITE
private val PES_ACCENT: Int get() = Color.rgb(240, 168, 60)
private val PES_INK: Int get() = Color.rgb(60, 38, 0)
private val SEGA_ACCENT: Int get() = Color.rgb(0, 125, 243)
private val SEGA_INK: Int get() = Color.WHITE

// États du flux lus en texte exact, comme le collecteur VERITAS : HS et l'heure
// théorique ne prouvent ni un direct ni une fin.
private val FEED_FINISH_WORDS = setOf("jeu termine", "match termine")
private val FEED_LIVE_WORDS = setOf("1ere mi temps", "2eme mi temps")

private fun feedStatusWord(value: String?): String =
    java.text.Normalizer.normalize(value.orEmpty(), java.text.Normalizer.Form.NFKD)
        .replace(Regex("\\p{M}+"), "")
        .lowercase(java.util.Locale.ROOT)
        .replace(Regex("[^0-9a-z]+"), " ")
        .trim()

class MainActivity : ComponentActivity() {
    // Deux files distinctes : les interactions (feed, profil) restent réactives
    // pendant qu'un calcul long (coupon, analyse) occupe le serveur.
    private val executor = Executors.newSingleThreadExecutor()
    // Profil et résumé de compte tournent en parallèle du flux : les mettre
    // dans la même file les aurait fait passer devant la liste des matchs.
    private val accountExecutor = Executors.newSingleThreadExecutor()
    private val longExecutor = Executors.newSingleThreadExecutor()
    private val logoExecutor = Executors.newFixedThreadPool(8)
    private val logoPending = java.util.concurrent.ConcurrentHashMap.newKeySet<String>()
    private val logoFailed = java.util.concurrent.ConcurrentHashMap.newKeySet<String>()
    private val logoCache = object : LruCache<String, android.graphics.Bitmap>(4096) {
        override fun sizeOf(key: String, value: android.graphics.Bitmap): Int = maxOf(1, value.byteCount / 1024)
    }
    private data class BookQuote(val odds: String, val indicator: String?)
    private data class ProfileHeroRefs(val view: View, val name: TextView, val badge: TextView, val avatarHost: FrameLayout)
    private val mainHandler = Handler(Looper.getMainLooper())
    private val cookies = CookieManager(null, CookiePolicy.ACCEPT_ORIGINAL_SERVER)
    private lateinit var api: ApiClient
    private lateinit var content: LinearLayout
    // Sélecteur réel / virtuel ancré sous l'en-tête : il ne défile pas avec la
    // liste, et n'existe que sur l'accueil.
    private var worldDock: LinearLayout? = null
    private lateinit var statusText: TextView
    private var busyOverlay: View? = null
    private var busyMessageView: TextView? = null
    private var busyElapsedView: TextView? = null
    private var busyCancelToken: CancelToken? = null
    private var busyCancelNote: String? = null
    private var busyStartedAt = 0L
    private var busyOwner = 0
    private var requestCounter = 0
    private var currentMatches = JSONArray()
    // Caches courts : on ne redemande pas au serveur ce qui vient d'être lu.
    private var feedCache: JSONArray? = null
    private var feedCacheAt = 0L
    private var feedCacheStale = false
    // Deux mondes séparés : « real » (football réel) et « fifa » (virtuel).
    // Chacun a son flux, son cache et ses filtres ; ils ne se mélangent jamais.
    private var feedWorld = "real"
    private var accountSummaryBody: String? = null
    private var accountSummaryAt = 0L
    private var profileCacheBody: String? = null
    private var profileCacheAt = 0L
    private var creditBadge: TextView? = null
    private var creditBadgeRefreshAt = 0L
    private var matchPageId: String? = null
    private var matchPageHtml: String? = null
    private var matchPageAt = 0L
    // Espace « Analyses » : le dernier match analysé est conservé pour que le
    // pronostic et l’analyse détaillée se consultent sans nouvelle requête.
    private var analysisZone: org.jsoup.nodes.Element? = null
    private var analysisFallback = ""
    private var analysisMatchId: String? = null
    private var analysisMatch: JSONObject? = null
    private var predictionImageData: JSONObject? = null
    private var predictionImageMatchId: String? = null
    private var pronosticPulse: ValueAnimator? = null
    private var assistantMessages = JSONArray()
    private var pendingExport: Pair<String, String>? = null
    private var pendingGallerySave: File? = null
    private var pendingPdfExport: Pair<String, ByteArray>? = null
    private var pendingWebFileCallback: ValueCallback<Array<Uri>>? = null
    private var profileAvatarUrl: String? = null
    private var pendingProfilePhotoReturn: (() -> Unit)? = null
    private var profileDisplayName = ""
    private var isAdminAccount = false
    private var trialPredictionAvailable = false
    private var currentUserId: Int? = null
    private var adminWebView: WebView? = null
    private var lastCouponSettings = JSONObject()
    private var currentRoute = "home"
    private var messageDetailOpen = false
    private data class AppScreen(val key: String, val redraw: () -> Unit)
    private val screenStack = ArrayDeque<AppScreen>()
    private var restoringScreen = false
    private val tabScreens = setOf("home", "coupon", "analysis", "tracking", "profile", "oracle")
    // Écran racine : l'orbe (Oracle) ou le prisme (Nexus), le flux sinon.
    private val rootRoute: String get() = if (hubUi) "oracle" else "home"
    private var oracleSelectedId: String? = null
    private var oracleOrbit: CouponStage? = null
    private var oracleRefreshRunnable: Runnable? = null
    // Jeton de chargement : seule la dernière requête du flux Oracle s'applique.
    private var oracleLoadToken = 0
    private var oracleStatusLabel: TextView? = null
    private var oracleReading: LinearLayout? = null
    private var oracleSettingsLine: TextView? = null
    private var oraclePicks: List<JSONObject> = emptyList()
    private var adminUsersSearch = ""
    private val navItems = LinkedHashMap<String, View>()
    private val preferenceSwitches = LinkedHashMap<String, CheckBox>()
    private var contentGeneration = 0
    private var headerHeightPx = 0
    private var navHeightPx = 0
    private data class UpdateInfo(
        val version: String,
        val versionCode: Long,
        val downloadUrl: String,
        val sha256: String?,
        val sizeBytes: Long,
        val notes: List<String> = emptyList(),
    )
    private var updateDialog: Dialog? = null
    private var updateProgress: Dialog? = null
    private var pendingUpdate: UpdateInfo? = null
    @Volatile private var updateDownloadId = 0
    @Volatile private var updateCheckInFlight = false
    // Le premier contrôle de la session ignore les fenêtres anti-répétition :
    // une version publiée entre deux lancements doit être proposée au démarrage.
    @Volatile private var updateCheckedSinceLaunch = false
    // Demandé en touchant la notification de mise à jour : le dialogue doit
    // sortir même après un « Plus tard ».
    @Volatile private var forceUpdatePrompt = false
    // File dédiée : une vérification de mise à jour lente ne doit jamais
    // retarder le chargement du flux de matchs.
    private val updateExecutor = Executors.newSingleThreadExecutor()
    private var navBar: LinearLayout? = null
    private var messagesFab: View? = null
    private var messagesFabBadge: TextView? = null
    private var messagesPreviewOverlay: FrameLayout? = null
    private var messagesPreviewSheet: LinearLayout? = null
    private var messagesPreviewList: LinearLayout? = null
    private var recentMessagePreviews = JSONArray()
    private var unreadMessagesCount = 0
    private var lastMessagesBadgeRefreshAt = 0L
    // Incrémenté à chaque déconnexion : une réponse réseau partie sous le
    // compte précédent ne doit jamais repeupler l'aperçu du suivant.
    private var messagesSessionGeneration = 0
    private var feedScroll: PullRefreshScrollView? = null
    private var pullHint: TextView? = null
    private var feedStatusLabel: TextView? = null
    private var feedAutoAllowed: (() -> Boolean)? = null
    private var feedSilentInFlight = false
    private var feedAtTop = true
    private var feedPulling = false
    // Nombre de lots affichés et taille du flux filtré courant : le défilement
    // ajoute un lot dès qu'on approche du bas.
    private var feedChunks = 1
    private var feedFilteredCount = 0
    private var feedRenderList: (() -> Unit)? = null
    private var realFeedComposeView: RealFeedComposeView? = null
    private var realFeedFixtureLookup: Map<String, JSONObject> = emptyMap()
    // Filtres appliqués au flux : null / 0 / ensemble vide signifient « tous ».
    private var feedSportFilter: String? = null
    private var feedStatusFilter = 0
    private var feedLeagueFilter: Set<String> = emptySet()
    private var feedLeagueLogos: Map<String, String> = emptyMap()
    private var feedFilterButton: LinearLayout? = null
    private var feedFilterBadge: TextView? = null
    // En-tête et bandeau du flux : le rôle du compte arrive après le premier
    // rendu, on les complète sur place au lieu de reconstruire la liste.
    private var feedToolbar: LinearLayout? = null
    private var feedTrialBanner: View? = null
    private var pullBusy = false
    private val feedRefreshHandler = Handler(Looper.getMainLooper())
    private var feedAutoRunnable: Runnable? = null
    // Signes de vie de surveillance : un toutes les minutes au premier plan.
    private val presenceHandler = Handler(Looper.getMainLooper())
    private val presenceExecutor = Executors.newSingleThreadExecutor()
    private var presenceRunnable: Runnable? = null
    private var presenceForeground = false
    // Repères réels de l'interface utilisés par le tutoriel : chaque écran
    // enregistre ses vues au moment où il les construit.
    private val tutorialAnchors = LinkedHashMap<String, View>()
    private var tutorialOverlay: TutorialOverlay? = null
    private var tutorialPending = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // Un seul dispatcher, avant comme après Android 13. Les écrans Views
        // gardent leur navigation, et Compose reçoit les propriétaires AndroidX.
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() { handleAppBack() }
        })
        // Restaure l'installation en attente après une rotation ou un passage
        // par l'écran système d'autorisation.
        savedInstanceState?.let { state ->
            val version = state.getString(STATE_UPDATE_VERSION)
            val versionCode = state.getLong(STATE_UPDATE_CODE, 0L)
            if (!version.isNullOrBlank() && versionCode > 0L) {
                pendingUpdate = UpdateInfo(
                    version = version,
                    versionCode = versionCode,
                    downloadUrl = resolveUpdateUrl(state.getString(STATE_UPDATE_URL).orEmpty()),
                    sha256 = state.getString(STATE_UPDATE_SHA),
                    sizeBytes = state.getLong(STATE_UPDATE_SIZE, 0L),
                )
            }
        }
        palette = paletteForMode(themeMode())
        novaUi = palette === NOVA_PALETTE
        oracleUi = themeMode() == THEME_MODE_ORACLE
        nexusUi = themeMode() == THEME_MODE_NEXUS || themeMode() == THEME_MODE_NEXUS_IVORY
        composeRealUi = themeMode() == THEME_MODE_COMPOSE_REAL
        // Le thème choisi dans Paramètres l’emporte sur celui du système ;
        // il couvre aussi la fenêtre et les dialogues, pas seulement les vues.
        when (themeMode()) {
            THEME_MODE_NOVA, THEME_MODE_ORACLE, THEME_MODE_COMPOSE_REAL -> setTheme(R.style.Theme_ORACXPRED_Nova)
            THEME_MODE_NEXUS -> setTheme(R.style.Theme_ORACXPRED_Nexus)
            THEME_MODE_NEXUS_IVORY -> setTheme(R.style.Theme_ORACXPRED_NexusIvoire)
            THEME_MODE_LIGHT -> setTheme(R.style.Theme_ORACXPRED_Light)
            THEME_MODE_DARK -> setTheme(R.style.Theme_ORACXPRED_Dark)
            THEME_MODE_MARS -> setTheme(R.style.Theme_ORACXPRED_Mars)
            THEME_MODE_AURORA -> setTheme(R.style.Theme_ORACXPRED_Aurora)
            THEME_MODE_IVORY -> setTheme(R.style.Theme_ORACXPRED_Ivoire)
            THEME_MODE_SLATE -> setTheme(R.style.Theme_ORACXPRED_Ardoise)
            THEME_MODE_FOREST -> setTheme(R.style.Theme_ORACXPRED_Foret)
            THEME_MODE_GRAPHITE -> setTheme(R.style.Theme_ORACXPRED_Graphite)
        }
        window.setBackgroundDrawable(android.graphics.drawable.ColorDrawable(NAVY))
        CookieHandler.setDefault(cookies)
        api = ApiClient(cookies, DeviceRegistrar.installId(this))
        CookieVault(this).restore(cookies, URL(SERVER_ORIGIN))
        // À partir d’Android 11, on gère nous-mêmes les marges système pour
        // que la barre d’onglets ne passe jamais sous la barre de navigation.
        if (Build.VERSION.SDK_INT >= 30) window.setDecorFitsSystemWindows(false)
        createShell()
        // La DecorView doit exister avant d’accéder au contrôleur des barres système,
        // sinon certains appareils lèvent une NullPointerException au démarrage.
        configureSystemBars()
        NotificationScheduler.initialize(this)
        checkForAppUpdate()
        DeviceRegistrar.refresh(this)
        val launchRoute = intent?.getStringExtra(EXTRA_NOTIFICATION_ROUTE)
        val launchMessageId = intent?.getStringExtra(EXTRA_NOTIFICATION_ID)
        // Après un changement d’apparence l’activité est recréée : on revient
        // sur l’écran quitté plutôt que de renvoyer l’utilisateur à l’accueil.
        val reopenScreen = intent?.getStringExtra(EXTRA_REOPEN_SCREEN)
        if (reopenScreen != null) intent?.removeExtra(EXTRA_REOPEN_SCREEN)
        if (hasSession()) {
            statusText.text = "Connecté"
            registerDevice()
            TrackingService.start(this)
            NotificationScheduler.scheduleImmediate(this)
            NotificationScheduler.syncKickoffSchedules(this)
            val launchGeneration = contentGeneration
            val homeLaunch = reopenScreen == null && launchRoute.isNullOrBlank() && launchMessageId.isNullOrBlank()
            // Le flux part avant le rafraîchissement du compte : profil + résumé
            // sont deux appels réseau qui laissaient la page vide plusieurs
            // secondes. Le bouton Admin et le bandeau d'essai, eux, se posent
            // dès que le rôle est connu (applyRoleToFeedChrome).
            if (homeLaunch && launchGeneration == contentGeneration && currentRoute == rootRoute) {
                if (hubUi) showOracle() else showMatches(load = true)
            }
            refreshAccountRole {
                if (reopenScreen != null) {
                    if (reopenScreen == "profile") showMore() else showSettings()
                } else if (!launchMessageId.isNullOrBlank()) {
                    // Le push désigne un message précis : on ouvre sa fiche.
                    intent?.removeExtra(EXTRA_NOTIFICATION_ID)
                    intent?.removeExtra(EXTRA_NOTIFICATION_ROUTE)
                    showMessageDetail(launchMessageId.toIntOrNull() ?: 0)
                } else if (!launchRoute.isNullOrBlank()) {
                    intent?.removeExtra(EXTRA_NOTIFICATION_ROUTE)
                    navigateNative(launchRoute)
                } else {
                    applyRoleToFeedChrome()
                }
            }
        } else {
            when {
                reopenScreen != null -> showMore()
                !launchMessageId.isNullOrBlank() -> showNotifications()
                launchRoute.isNullOrBlank() -> if (hubUi) showOracle() else showMatches(load = true)
                else -> {
                    intent?.removeExtra(EXTRA_NOTIFICATION_ROUTE)
                    navigateNative(launchRoute)
                }
            }
        }
        maybeRequestNotificationPermission()
        maybeRequestAutoStart()
    }

    private fun maybeRequestAutoStart() {
        if (!hasSession()) return
        if (!NotificationHelper.notificationsEnabled(this)) return
        if (!BackgroundReliability.batteryOptimized(this)) return
        val store = NotificationStore(this)
        if (store.autoStartPrompted()) return
        store.markAutoStartPrompted()
        AlertDialog.Builder(this)
            .setTitle("Alertes sans ouvrir l’application")
            .setMessage("Comme WhatsApp, ORACXPRED peut se rallumer seul après un redémarrage " +
                    "et vérifier les résultats en arrière-plan. Autorisez le démarrage " +
                    "automatique et retirez la limite de batterie.")
            .setNegativeButton("Plus tard", null)
            .setPositiveButton("Configurer") { _, _ -> showAutoStartDialog() }
            .show()
    }

    private fun createShell() {
        val scale = resources.configuration.fontScale.coerceIn(1f, 2.2f)
        headerHeightPx = dp((62 + (scale - 1f) * 44f).toInt())
        val navItemHeight = dp((50 + (scale - 1f) * 12f).toInt())
        val navBarHeight = navItemHeight + dp(8)
        navHeightPx = navBarHeight + dp(12)
        val sidePadding = contentSidePadding()
        val landscape = resources.configuration.orientation == Configuration.ORIENTATION_LANDSCAPE
        // Certains appareils dessinent la barre d’onglets derrière la barre de
        // navigation gestuelle. On réserve sa hauteur même si les encarts
        // système ne sont pas transmis au contenu.
        val navBarFallback = resources.getIdentifier("navigation_bar_height", "dimen", "android")
            .let { if (it > 0) resources.getDimensionPixelSize(it) else 0 }
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(NAVY)
            setPadding(0, 0, 0, navBarFallback)
            // Le contenu occupe tout l’écran : on réserve explicitement la
            // barre d’état et la barre de navigation pour rester lisible.
            if (Build.VERSION.SDK_INT >= 30) {
                setOnApplyWindowInsetsListener { view, insets ->
                    val bars = insets.getInsets(WindowInsets.Type.systemBars())
                    view.setPadding(bars.left, bars.top, bars.right,
                        maxOf(bars.bottom, navBarFallback))
                    insets
                }
            }
        }
        val header = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(sidePadding, dp(11), sidePadding, dp(11))
            setBackgroundColor(PANEL)
            elevation = dp(2).toFloat()
        }
        val identity = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        identity.addView(label("ORACXPRED", 19f, LIME, bold = true).apply { letterSpacing = if (novaUi) 0.14f else 0.02f })
        identity.addView(label("PRONOSTICS FOOTBALL", 9f, MUTED, bold = true).apply { letterSpacing = if (novaUi) 0.2f else 0.08f })
        val brand = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        brand.addView(ImageView(this).apply {
            setImageResource(R.drawable.ic_brand_mark)
            contentDescription = null
        }, LinearLayout.LayoutParams(dp(30), dp(30)).apply { rightMargin = dp(9) })
        brand.addView(identity, LinearLayout.LayoutParams(0, -2, 1f))
        header.addView(brand, LinearLayout.LayoutParams(0, -2, 1f))
        // Pastille de solde : visible sur tous les écrans, alimentée par la
        // valeur locale puis rafraîchie par /api/account/summary.
        creditBadge = label("", 11f, LIME, bold = true).apply {
            gravity = Gravity.CENTER
            setPadding(dp(9), dp(5), dp(9), dp(5))
            minHeight = dp(34)
            maxWidth = dp(72)
            maxLines = 1
            ellipsize = android.text.TextUtils.TruncateAt.END
            background = pillBackground(SOFT_PURPLE)
            visibility = View.GONE
            isFocusable = true
            contentDescription = "Solde de prédictions"
            setOnClickListener { if (hasSession()) showCredits() else showLogin() }
        }
        header.addView(creditBadge, LinearLayout.LayoutParams(-2, -2).apply { leftMargin = dp(8) })
        statusText = label("Connexion requise", 11f, ACCENT_DARK, bold = true).apply {
            gravity = Gravity.CENTER
            setPadding(dp(10), dp(6), dp(10), dp(6))
            maxLines = 2
            minHeight = dp(48)
            maxWidth = dp(190)
            ellipsize = android.text.TextUtils.TruncateAt.END
            background = pillBackground(SOFT_PURPLE)
            isFocusable = true
        }
        statusText.setOnClickListener { if (hasSession()) showMore() else showLogin() }
        header.addView(statusText, LinearLayout.LayoutParams(-2, -2).apply { leftMargin = dp(10) })
        root.addView(header, LinearLayout.LayoutParams(-1, headerHeightPx))
        if (novaUi) {
            // Liseré cyan → violet : la seule ligne lumineuse de la coque.
            root.addView(View(this).apply {
                background = GradientDrawable(
                    GradientDrawable.Orientation.LEFT_RIGHT,
                    intArrayOf(palette.gradientStart, palette.gradientEnd)
                )
                alpha = 0.6f
            }, LinearLayout.LayoutParams(-1, dp(1)))
        }
        // Barre fixe des deux mondes : elle reste sous l'en-tête pendant que la
        // liste défile, et les autres écrans la masquent via clearContent().
        val dock = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(sidePadding, dp(2), sidePadding, dp(8))
            visibility = View.GONE
        }
        worldDock = dock
        root.addView(dock, LinearLayout.LayoutParams(-1, -2))

        val scroll = PullRefreshScrollView(this).apply {
            setFillViewport(true)
            clipToPadding = false
            overScrollMode = View.OVER_SCROLL_NEVER
            onPull = { fraction ->
                // L'auto-actualisation doit se taire pendant qu'un doigt tire.
                feedPulling = fraction > 0f
                showPullHint(fraction)
            }
            onRefresh = {
                if (currentRoute == "home") {
                    // La pastille reste affichée jusqu'à l'arrivée des données.
                    pullBusy = true
                    pullHint?.text = "Actualisation…"
                    pullHint?.alpha = 1f
                    showMatches(load = true, force = true, silent = true)
                }
                // Chaque tirage revérifie la version publiée, hors du thread
                // d'interface : une mise à jour sort en notification et en carte.
                checkForAppUpdate(force = true)
            }
            setOnScrollChangeListener { view, _, top, _, _ ->
                feedAtTop = top == 0
                maybeLoadMoreFeed(view)
            }
        }
        feedScroll = scroll
        content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(sidePadding, dp(if (landscape) 14 else 20), sidePadding, dp(if (landscape) 18 else 28))
        }
        scroll.addView(content)
        // L'indicateur de tirage flotte au-dessus du contenu, pour rester
        // visible quel que soit l'écran affiché.
        val scrollHost = FrameLayout(this)
        scrollHost.addView(scroll, FrameLayout.LayoutParams(-1, -1))
        val hint = label("", 11f, ACCENT_DARK, bold = true).apply {
            gravity = Gravity.CENTER
            setPadding(dp(12), dp(7), dp(12), dp(7))
            background = pillBackground(SOFT_PURPLE)
            alpha = 0f
        }
        pullHint = hint
        scrollHost.addView(hint, FrameLayout.LayoutParams(-2, -2, Gravity.TOP or Gravity.CENTER_HORIZONTAL).apply { topMargin = dp(8) })
        val messagesButton = FrameLayout(this).apply {
            background = GradientDrawable().apply {
                setColor(PANEL)
                cornerRadius = dp(18).toFloat()
                setStroke(dp(1), LINE)
            }
            elevation = dp(8).toFloat()
            isClickable = true
            isFocusable = true
            contentDescription = "Messages"
            setOnClickListener { showMessagesPreview() }
            tactile(0.94f)
        }
        messagesButton.addView(ImageView(this).apply {
            setImageResource(R.drawable.ic_bell)
            setColorFilter(LIME)
            contentDescription = null
        }, FrameLayout.LayoutParams(dp(23), dp(23), Gravity.CENTER))
        val badge = label("", 9f, Color.WHITE, bold = true).apply {
            gravity = Gravity.CENTER
            minWidth = dp(18)
            minHeight = dp(18)
            setPadding(dp(4), 0, dp(4), 0)
            background = GradientDrawable().apply {
                shape = GradientDrawable.OVAL
                setColor(DANGER)
                setStroke(dp(2), NAVY)
            }
            visibility = View.GONE
        }
        messagesFabBadge = badge
        messagesButton.addView(badge, FrameLayout.LayoutParams(-2, -2, Gravity.TOP or Gravity.END).apply {
            topMargin = -dp(4)
            marginEnd = -dp(4)
        })
        messagesFab = messagesButton
        scrollHost.addView(messagesButton, FrameLayout.LayoutParams(dp(52), dp(52), Gravity.BOTTOM or Gravity.END).apply {
            rightMargin = dp(15)
            bottomMargin = dp(14)
        })
        root.addView(scrollHost, LinearLayout.LayoutParams(-1, 0, 1f))

        val nav = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
            setPadding(dp(5), dp(5), dp(5), dp(5))
            background = GradientDrawable().apply { setColor(PANEL); cornerRadius = dp(19).toFloat(); setStroke(dp(1), LINE) }
            elevation = dp(10).toFloat()
        }
        // Disposition Oracle ou Nexus : le hub prend la tête des onglets et
        // remplace l'onglet Pronostics (le prisme ou l'orbe génère le coupon,
        // « Réglages » ouvre le formulaire complet). Cinq onglets dans les deux cas.
        val navItemsSpec = if (hubUi) listOf(
            Triple("oracle", "◉", if (nexusUi) "Nexus" else "Oracle"), Triple("home", "▦", "Matchs"),
            Triple("analysis", "◎", "Analyses"), Triple("tracking", "⌁", "Suivi"),
            Triple("profile", "●", "Profil")
        ) else listOf(
            Triple("home", "▦", "Matchs"), Triple("coupon", "▤", "Pronostics"),
            Triple("analysis", "◎", "Analyses"), Triple("tracking", "⌁", "Suivi"),
            Triple("profile", "●", "Profil")
        )
        navItemsSpec.forEach { (route, _, title) ->
            val button = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                gravity = Gravity.CENTER
                setPadding(dp(2), dp(3), dp(2), dp(3))
                isClickable = true
                isFocusable = true
                minimumHeight = dp(48)
                contentDescription = title
                setOnClickListener { navigateNative(route) }
                tactile(0.94f)
            }
            button.addView(NavIconView(this, if (nexusUi && route == "oracle") "nexus" else route), LinearLayout.LayoutParams(dp(19), dp(19)))
            button.addView(label(title, 9f, MUTED, bold = true).apply { gravity = Gravity.CENTER })
            button.tag = route
            navItems[route] = button
            nav.addView(button, LinearLayout.LayoutParams(0, navItemHeight, 1f))
        }
        navBar = nav
        val navWidth = dp(minOf(resources.configuration.screenWidthDp - 20, 720).coerceAtLeast(280))
        val navWrap = FrameLayout(this).apply {
            setPadding(dp(10), dp(4), dp(10), dp(8))
            setBackgroundColor(Color.TRANSPARENT)
            addView(nav, FrameLayout.LayoutParams(navWidth, navBarHeight, Gravity.BOTTOM or Gravity.CENTER_HORIZONTAL))
        }
        root.addView(navWrap, LinearLayout.LayoutParams(-1, navHeightPx))
        setContentView(root)
        installMessagesPreviewOverlay()
        updateNavActive(rootRoute)
        applyAuthNavigation()
    }

    /** Les onglets de compte restent visibles uniquement lorsqu'une session existe. */
    private fun applyAuthNavigation() {
        navItems["tracking"]?.visibility = if (hasSession()) View.VISIBLE else View.GONE
        messagesFab?.visibility = if (hasSession()) View.VISIBLE else View.GONE
        if (hasSession()) refreshMessagesBadge()
        // La session peut arriver après onResume (restauration du cookie).
        startPresencePulse()
    }

    private fun refreshMessagesBadge(force: Boolean = false) {
        if (!hasSession()) {
            messagesFabBadge?.visibility = View.GONE
            return
        }
        val now = System.currentTimeMillis()
        if (!force && now - lastMessagesBadgeRefreshAt < 60_000L) return
        lastMessagesBadgeRefreshAt = now
        val generation = messagesSessionGeneration
        executor.execute {
            val result = runCatching { api.get("/api/notifications/inbox?limit=4") }.getOrNull()
            val json = result?.takeIf { it.ok }?.jsonOrNull()
            if (json?.optBoolean("success") != true) return@execute
            val unread = json.optInt("unread_count", 0).coerceAtLeast(0)
            val rows = json.optJSONArray("notifications") ?: json.optJSONArray("events") ?: JSONArray()
            var previews = JSONArray()
            for (index in 0 until minOf(3, rows.length())) {
                rows.optJSONObject(index)?.let(previews::put)
            }
            // L'ancien flux d'événements est chronologique, sauf s'il a été
            // demandé en ordre descendant (repli de la boîte de réception).
            if (json.has("events") && json.optString("order", "asc") != "desc") {
                val reversed = JSONArray()
                for (index in previews.length() - 1 downTo 0) previews.optJSONObject(index)?.let(reversed::put)
                previews = reversed
            }
            val resolved = previews
            mainHandler.post {
                // Déconnexion ou changement de compte entre-temps : la réponse
                // appartient au compte précédent et ne doit pas s'afficher.
                if (generation != messagesSessionGeneration) return@post
                recentMessagePreviews = resolved
                updateMessagesBadgeCount(unread)
                renderMessagesPreview()
            }
        }
    }

    private fun updateNavActive(route: String) {
        val changed = currentRoute != route
        currentRoute = route
        feedScroll?.pullEnabled = route == "home"
        val bar = navBar ?: return
        for (i in 0 until bar.childCount) {
            val item = bar.getChildAt(i) as? LinearLayout ?: continue
            val active = item.tag == route
            item.background = if (active) {
                if (novaUi) GradientDrawable(
                    GradientDrawable.Orientation.TL_BR,
                    intArrayOf(palette.gradientStart, palette.gradientEnd)
                ).apply { cornerRadius = dp(14).toFloat() }
                else GradientDrawable().apply { setColor(SOFT_PURPLE); cornerRadius = dp(12).toFloat() }
            } else null
            val activeInk = if (novaUi) palette.onGradient else ACCENT_DARK
            val icon = item.getChildAt(0) as? NavIconView
            icon?.iconColor = if (active) activeInk else MUTED
            (item.getChildAt(1) as? TextView)?.setTextColor(if (active) activeInk else MUTED)
            if (icon != null) {
                icon.animate().cancel()
                if (active && changed) {
                    // Rebond de l'icône qui devient l'onglet courant.
                    icon.scaleX = 0.82f
                    icon.scaleY = 0.82f
                    icon.animate().scaleX(1f).scaleY(1f)
                        .setDuration(280L)
                        .setInterpolator(OvershootInterpolator(1.8f))
                        .start()
                } else {
                    icon.scaleX = 1f
                    icon.scaleY = 1f
                }
            }
        }
    }

    private fun noteScreen(key: String, redraw: () -> Unit) {
        if (restoringScreen) return
        val existing = screenStack.indexOfLast { it.key == key }
        if (key in tabScreens) {
            screenStack.clear()
        } else if (existing >= 0) {
            while (screenStack.lastIndex > existing) screenStack.removeLast()
            screenStack.removeLast()
        }
        screenStack.addLast(AppScreen(key, redraw))
        while (screenStack.size > 20) screenStack.removeFirst()
    }

    private fun restorePreviousScreen() {
        if (screenStack.size > 1) {
            screenStack.removeLast()
            restoringScreen = true
            try {
                screenStack.last().redraw()
            } finally {
                restoringScreen = false
            }
        } else if (screenStack.lastOrNull()?.key != rootRoute) {
            if (hubUi) showOracle() else showMatches(load = true)
        } else {
            finish()
        }
    }

    private var lastBackAt = 0L

    private fun handleAppBack() {
        val now = android.os.SystemClock.uptimeMillis()
        if (now - lastBackAt < 300) return
        lastBackAt = now
        if (messagesPreviewOverlay?.visibility == View.VISIBLE) {
            hideMessagesPreview()
            return
        }
        tutorialOverlay?.let { tour ->
            if (tour.hasPrevious()) tour.previous() else tour.dismiss(skipped = true)
            return
        }
        if (busyOwner != 0) { cancelVisibleRequest(); return }
        val web = adminWebView
        if (web != null && web.parent === content && web.canGoBack()) {
            web.goBack()
            return
        }
        restorePreviousScreen()
    }

    /** Adresse du flux du monde actif : réel, FIFA et PES ont chacun la leur. */
    private fun feedEndpoint(): String = when (feedWorld) {
        "real" -> "/api/feed/real"
        "pes" -> "/api/feed/pes"
        else -> "/api/feed"
    }

    private fun isSegaWorld(world: String = feedWorld): Boolean = world == "sega"

    /** Flux SEGA : appel direct 1xBet depuis l'app, sans passer par le site. */
    private fun feedResult(world: String = feedWorld): ApiResult {
        if (world != "sega") return api.get(feedEndpoint())
        val json = runCatching { SegaEngine.fetchFeed() }.getOrNull()
            ?: return ApiResult(false, 0, "", SegaEngine.FEED_UNAVAILABLE)
        return if (json.optBoolean("Success")) {
            ApiResult(true, 200, json.toString())
        } else {
            ApiResult(false, 0, "", json.optString("Error").ifBlank { SegaEngine.FEED_UNAVAILABLE })
        }
    }

    /** Le cache disque est propre à chaque monde : jamais de liste mixte. */
    private fun feedCacheFile(): File = File(filesDir, when (feedWorld) {
        "real" -> "feed_cache_real.json"
        "pes" -> "feed_cache_pes.json"
        "sega" -> "feed_cache_sega.json"
        else -> FEED_DISK_CACHE_FILE
    })

    /** Bascule de monde : caches et filtres repartent de zéro, puis rechargement. */
    private fun switchFeedWorld(world: String) {
        if (feedWorld == world) return
        feedWorld = world
        feedCache = null
        feedCacheAt = 0L
        feedCacheStale = false
        feedSportFilter = null
        feedLeagueFilter = emptySet()
        feedStatusFilter = 0
        feedChunks = 1
        showMatches(load = true, force = true)
    }

    private fun feedWorldSubtitle(): String = when (feedWorld) {
        "real" -> "Football réel · cotes 1X2"
        "pes" -> "PES virtuel · cotes du flux · modèle Solana"
        "sega" -> "SEGA Football · cotes du flux · modèle Sega"
        else -> "FIFA virtuel · cotes 1X2"
    }

    private fun addWorldSwitch() {
        val dock = worldDock ?: return
        dock.removeAllViews()
        dock.addView(worldSwitch())
        dock.visibility = View.VISIBLE
    }

    /** Sélecteur des trois mondes : la liste, elle, garde sa carte habituelle. */
    private fun worldSwitch(): View {
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(dp(4), dp(4), dp(4), dp(4))
            background = softBox(999)
        }
        row.addView(worldChip("Réel", "real", REAL_ACCENT, REAL_INK),
            LinearLayout.LayoutParams(0, -2, 1f))
        row.addView(worldChip("FIFA", "fifa", VIRTUAL_ACCENT, VIRTUAL_INK),
            LinearLayout.LayoutParams(0, -2, 1f).apply { leftMargin = dp(4) })
        row.addView(worldChip("PES", "pes", PES_ACCENT, PES_INK),
            LinearLayout.LayoutParams(0, -2, 1f).apply { leftMargin = dp(4) })
        row.addView(worldChip("SEGA", "sega", SEGA_ACCENT, SEGA_INK),
            LinearLayout.LayoutParams(0, -2, 1f).apply { leftMargin = dp(4) })
        return row
    }

    private fun worldChip(
        text: String,
        world: String,
        accent: Int,
        ink: Int,
        selectedWorld: String = feedWorld,
        onPick: (String) -> Unit = { switchFeedWorld(it) }
    ): LinearLayout {
        val selected = selectedWorld == world
        val chip = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
            setPadding(dp(8), dp(9), dp(8), dp(9))
            background = if (selected) roundedFill(accent, 999) else GradientDrawable()
            isClickable = true
            isFocusable = true
            isSelected = selected
            contentDescription = text + if (selected) ", sélectionné" else ""
            setOnClickListener { onPick(world) }
            tactile(0.97f)
        }
        chip.addView(View(this).apply { background = roundedFill(accent, 999) },
            LinearLayout.LayoutParams(dp(8), dp(8)).apply { rightMargin = dp(7) })
        chip.addView(label(text, 12f, if (selected) ink else MUTED, bold = true).apply {
            maxLines = 1
            ellipsize = android.text.TextUtils.TruncateAt.END
        })
        return chip
    }

    // ─────────────────── Thèmes « Oracle » et « Nexus » ───────────────────
    // Dispositions optionnelles : orbe central (Oracle) ou prisme (Nexus) qui
    // génère le coupon, matchs en orbite ou sur l'horizon, lecture du match
    // choisi. Les données, les moteurs et les règles de génération restent
    // ceux de l'application ; seules la mise en page et la palette changent.

    private fun oracleColors(): OracleColors = OracleColors(
        NAVY, PANEL, WHITE, MUTED, LINE, LIME, GRADIENT_START, GRADIENT_END,
        LIVE_TEXT, palette.onGradient, SOFT_PURPLE, light = !isNightMode()
    )

    private fun oracleWorldName(world: String = feedWorld): String = when (world) {
        "real" -> "football réel"
        "pes" -> "PES virtuel"
        "sega" -> "SEGA Football"
        else -> "FIFA virtuel"
    }

    private fun oracleClock(at: Long): String =
        java.text.SimpleDateFormat("HH:mm", java.util.Locale.getDefault()).format(java.util.Date(at))

    /** « dans 12 min », « dans 2 h 05 » ou vide si le coup d'envoi est passé. */
    private fun oracleCountdown(match: JSONObject): String {
        val start = match.optLong("S", 0) * 1000
        if (start <= 0) return ""
        val minutes = (start - System.currentTimeMillis()) / 60_000
        return when {
            minutes < 1 -> ""
            minutes < 60 -> "dans $minutes min"
            else -> "dans ${minutes / 60} h ${(minutes % 60).toString().padStart(2, '0')}"
        }
    }

    /** Probabilités implicites des cotes 1X2, marge du bookmaker retirée. */
    private fun oracleImplied(match: JSONObject): FloatArray? {
        val odds = oddsMap(match)
        val values = listOf(1, 2, 3).map { key ->
            odds[key]?.replace(',', '.')?.trim()?.toDoubleOrNull()?.takeIf { it > 1.0 } ?: return null
        }
        val inverse = values.map { 1.0 / it }
        val total = inverse.sum().takeIf { it > 0 } ?: return null
        return FloatArray(3) { (inverse[it] / total).toFloat() }
    }

    private fun oraclePercent(value: Float): String = "${(value * 100).toInt()} %"

    /** Matchs mis en orbite : le direct d'abord, puis les prochains coups d'envoi. */
    private fun oracleCandidates(matches: JSONArray): List<JSONObject> {
        val live = mutableListOf<JSONObject>()
        val upcoming = mutableListOf<JSONObject>()
        for (i in 0 until matches.length()) {
            val match = matches.optJSONObject(i) ?: continue
            when (matchStatus(match)) {
                "En direct" -> live.add(match)
                "À venir" -> upcoming.add(match)
            }
        }
        upcoming.sortBy { it.optLong("S", Long.MAX_VALUE).takeIf { s -> s > 0 } ?: Long.MAX_VALUE }
        return (live + upcoming).take(8)
    }

    private fun oracleNode(match: JSONObject): OracleNode {
        val status = matchStatus(match)
        val live = status == "En direct"
        val caption = if (live) feedScoreText(match, status).let { if (it == "VS") "DIRECT" else it }
            else match.optLong("S", 0).takeIf { it > 0 }?.let { oracleClock(it * 1000) } ?: "À VENIR"
        // Part implicite du favori : les cotes 1X2 normalisées. Elle alimente
        // l'anneau du prisme Nexus ; Oracle l'ignore. La marge du bookmaker est
        // retirée par la normalisation, et zéro signale des cotes manquantes.
        val odds = oddsMap(match)
        val prices = listOf(1, 2, 3).mapNotNull { key ->
            odds[key]?.replace(',', '.')?.trim()?.toDoubleOrNull()?.takeIf { it > 1.0 }
        }
        val edge = nexusFavoriteShare(prices)
        val oddsLabel = listOf(1 to "1", 2 to "X", 3 to "2")
            .mapNotNull { (key, name) -> odds[key]?.takeIf { it.isNotBlank() }?.let { "$name $it" } }
            .joinToString(" · ")
        return OracleNode(
            id = match.optString("I"),
            home = match.optString("O1", "Domicile"),
            away = match.optString("O2", "Extérieur"),
            homeLogo = feedLogoUrl(match, "O1IMG", "O1I", "logo_teams"),
            awayLogo = feedLogoUrl(match, "O2IMG", "O2I", "logo_teams"),
            caption = caption,
            live = live,
            edge = edge,
            odds = oddsLabel
        )
    }

    /** Charge les logos de l'orbite (mémoire, disque puis réseau) et la redessine. */
    private fun warmOracleLogos(nodes: List<OracleNode>) {
        val urls = nodes.flatMap { listOf(it.homeLogo, it.awayLogo) }.filter(String::isNotBlank).distinct()
        urls.forEach { url ->
            if (logoCache.get(url) != null || url in logoFailed || !logoPending.add(url)) return@forEach
            logoExecutor.execute {
                try {
                    val disk = logoDiskFile(url)
                    val bitmap = (if (disk.isFile) BitmapFactory.decodeFile(disk.absolutePath) else null)
                        ?: downloadLogo(url)?.also { fresh ->
                            runCatching {
                                disk.parentFile?.mkdirs()
                                FileOutputStream(disk).use { fresh.compress(android.graphics.Bitmap.CompressFormat.PNG, 92, it) }
                            }
                        }
                    if (bitmap != null) {
                        logoFailed.remove(url)
                        logoCache.put(url, bitmap)
                        mainHandler.post { oracleOrbit?.redraw() }
                    } else logoFailed.add(url)
                } finally {
                    logoPending.remove(url)
                }
            }
        }
    }

    private fun showOracle() {
        updateNavActive("oracle")
        noteScreen("oracle") { showOracle() }
        clearContent()
        showPullHint(0f)
        oracleOrbit = null
        oracleStatusLabel = null
        oracleReading = null
        oracleSettingsLine = null
        worldDock?.let { dock ->
            dock.removeAllViews()
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                setPadding(dp(4), dp(4), dp(4), dp(4))
                background = softBox(999)
            }
            row.addView(worldChip("Réel", "real", REAL_ACCENT, REAL_INK, onPick = ::oracleSwitchWorld),
                LinearLayout.LayoutParams(0, -2, 1f))
            row.addView(worldChip("FIFA", "fifa", VIRTUAL_ACCENT, VIRTUAL_INK, onPick = ::oracleSwitchWorld),
                LinearLayout.LayoutParams(0, -2, 1f).apply { leftMargin = dp(4) })
            row.addView(worldChip("PES", "pes", PES_ACCENT, PES_INK, onPick = ::oracleSwitchWorld),
                LinearLayout.LayoutParams(0, -2, 1f).apply { leftMargin = dp(4) })
            row.addView(worldChip("SEGA", "sega", SEGA_ACCENT, SEGA_INK, onPick = ::oracleSwitchWorld),
                LinearLayout.LayoutParams(0, -2, 1f).apply { leftMargin = dp(4) })
            dock.addView(row)
            dock.visibility = View.VISIBLE
        }
        val existing = feedCache ?: readFeedDiskCache()?.also {
            feedCache = it.first
            feedCacheAt = it.second
            feedCacheStale = true
        }?.first
        renderOracle(existing)
        if (existing == null || !isFresh(feedCacheAt, FEED_CACHE_MS)) loadOracleFeed() else scheduleOracleRefresh()
    }

    private fun oracleSwitchWorld(world: String) {
        if (feedWorld == world) return
        feedWorld = world
        feedCache = null
        feedCacheAt = 0L
        feedCacheStale = false
        feedSportFilter = null
        feedLeagueFilter = emptySet()
        feedStatusFilter = 0
        feedChunks = 1
        oracleSelectedId = null
        rememberOracleSelection(null)
        showOracle()
    }

    /** Lecture du flux du monde actif ; seule la dernière réponse s'applique. */
    private fun loadOracleFeed() {
        val token = ++oracleLoadToken
        val world = feedWorld
        val generation = contentGeneration
        oracleStatusLabel?.text = "Lecture du flux…"
        executor.execute {
            val result = runCatching { feedResult(world) }
                .getOrElse { ApiResult(false, 0, "", it.message ?: "Erreur réseau") }
            mainHandler.post {
                if (token != oracleLoadToken || generation != contentGeneration ||
                    currentRoute != "oracle" || world != feedWorld) return@post
                if (result.status == 401 && hasSession()) {
                    expireSession()
                    return@post
                }
                val json = result.jsonOrNull()
                if (!result.ok || json == null || !json.optBoolean("Success")) {
                    if (feedCache == null) {
                        clearContent()
                        worldDock?.visibility = View.VISIBLE
                        renderOracle(null, failure = result.errorMessage("Le flux de matchs est indisponible."))
                    } else {
                        oracleStatusLabel?.text = "Actualisation impossible · " + feedUpdatedLabel(feedCacheStale, feedCache?.length() ?: 0)
                    }
                    scheduleOracleRefresh()
                    return@post
                }
                val matches = json.optJSONArray("Value") ?: JSONArray()
                feedCache = matches
                feedCacheAt = System.currentTimeMillis()
                feedCacheStale = json.optBoolean("stale")
                writeFeedDiskCache(matches, feedCacheAt)
                val hadOrbit = oracleOrbit != null
                val hasNodes = oracleCandidates(matches).isNotEmpty()
                if (hadOrbit && hasNodes) updateOracle(matches) else {
                    clearContent()
                    worldDock?.visibility = View.VISIBLE
                    renderOracle(matches)
                }
                scheduleOracleRefresh()
            }
        }
    }

    private fun scheduleOracleRefresh() {
        oracleRefreshRunnable?.let { feedRefreshHandler.removeCallbacks(it) }
        val generation = contentGeneration
        val runnable = Runnable {
            if (generation != contentGeneration || currentRoute != "oracle") return@Runnable
            loadOracleFeed()
        }
        oracleRefreshRunnable = runnable
        feedRefreshHandler.postDelayed(runnable, ORACLE_REFRESH_MS)
    }

    private fun oracleStatusText(matches: JSONArray?): String {
        if (matches == null) return "Lecture du flux…"
        val count = oraclePicks.size
        val stamp = oracleClock(feedCacheAt)
        val base = if (count == 0) "Aucun match ${if (nexusUi) "sur l'horizon" else "en orbite"}"
            else "$count match${if (count > 1) "s" else ""} ${if (nexusUi) "sur l'horizon" else "en orbite"}"
        return "$base · ${if (feedCacheStale) "flux en cache" else "actualisé"} à $stamp"
    }

    private fun renderOracle(matches: JSONArray?, failure: String? = null) {
        val generation = contentGeneration
        content.addView(label("${if (nexusUi) "NEXUS" else "L'ORACLE"} · ${oracleWorldName().uppercase(java.util.Locale.FRENCH)}", 11f, LIME, bold = true).apply {
            letterSpacing = 0.14f
        }, fullWidth())
        oraclePicks = if (matches == null) emptyList() else oracleCandidates(matches)
        val totalHorizon = if (matches == null) 0 else oracleHorizonTotal(matches)
        if (oracleSelectedId == null) oracleSelectedId = savedOracleSelection()
        val status = label(oracleStatusText(matches), 12f, MUTED).withMargin(top = 2)
        oracleStatusLabel = status
        content.addView(status)

        if (failure != null) {
            content.addView(messageCard(failure), fullWidth().also { it.topMargin = dp(14) })
            content.addView(secondaryButton("Réessayer") { loadOracleFeed() }, fullWidth().also { it.topMargin = dp(10) })
            return
        }
        if (matches == null) {
            content.addView(label(if (nexusUi) "Le prisme se charge…" else "L'orbe se charge…", 14f, MUTED).withMargin(top = 18))
            return
        }
        if (oraclePicks.isEmpty()) {
            // Le prisme reste visible, en veille : l'écran vide garde son identité.
            if (nexusUi) {
                val idle = NexusStageView(this, oracleColors())
                oracleOrbit = idle
                idle.setNodes(emptyList())
                content.addView(idle, fullWidth().also { it.topMargin = dp(4) })
            }
            content.addView(messageCard("Aucun match en direct ou à venir dans le flux ${oracleWorldName()} pour l'instant. L'écran se met à jour tout seul chaque minute."),
                fullWidth().also { it.topMargin = dp(10) })
            content.addView(secondaryButton("Voir tous les matchs") { showMatches(load = true) },
                fullWidth().also { it.topMargin = dp(10) })
            return
        }

        val stage: CouponStage = if (nexusUi) NexusStageView(this, oracleColors()) else OracleOrbitView(this, oracleColors())
        val orbit = stage.apply {
            logoProvider = { url -> logoCache.get(url) }
            onCoreTap = { oracleGenerate() }
            onNodeTap = { index -> oracleSelect(index) }
        }
        (orbit as? NexusStageView)?.let { nexus ->
            nexus.totalMatches = totalHorizon
            nexus.onNodeOpen = { index ->
                oraclePicks.getOrNull(index)?.let { showOracleMatch(it) }
            }
        }
        oracleOrbit = orbit
        val stageView = orbit as View
        val nodes = oraclePicks.map(::oracleNode)
        orbit.setNodes(nodes)
        orbit.selectedIndex = oraclePicks.indexOfFirst { it.optString("I") == oracleSelectedId }.coerceAtLeast(0)
        oracleSelectedId = oraclePicks.getOrNull(orbit.selectedIndex)?.optString("I")
        rememberOracleSelection(oracleSelectedId)
        warmOracleLogos(nodes)

        val reading = if (nexusUi) nexusCardColumn() else cardColumn()
        oracleReading = reading
        fillOracleReading()

        val settings = label(oracleSettingsText(), 12f, MUTED).apply {
            gravity = Gravity.CENTER
            setPadding(dp(12), dp(12), dp(12), dp(12))
            background = if (nexusUi) nexusSoftBox(14) else softBox(14)
            isClickable = true
            isFocusable = true
            contentDescription = "Réglages du coupon : ${oracleSettingsText()}"
            setOnClickListener {
                if (generation != contentGeneration) return@setOnClickListener
                lastCouponSettings = JSONObject(lastCouponSettings.toString()).put("world", feedWorld)
                showCouponForm()
            }
            tactile(0.98f)
        }
        oracleSettingsLine = settings

        val help = label(
            if (nexusUi) "Touchez le prisme pour forger le coupon, ou un match sur l'horizon pour le lire. Double-touchez un match pour ouvrir sa fiche. L'anneau gradué indique la part implicite du favori, calculée sur les cotes 1X2."
            else "Touchez l'orbe pour générer le coupon avec ces réglages, ou un match en orbite pour le lire.",
            11f, MUTED
        ).apply { gravity = Gravity.CENTER }

        // Tablette et paysage : la scène à gauche, la lecture et les réglages à
        // droite, au lieu d'empiler quatre blocs et de repousser le prisme.
        val wide = nexusUi && resources.configuration.screenWidthDp >= 600
        if (wide) {
            val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
            row.addView(stageView, LinearLayout.LayoutParams(0, -2, 1.08f))
            val right = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
            right.addView(reading, fullWidth())
            right.addView(settings, fullWidth().also { it.topMargin = dp(10) })
            right.addView(help, fullWidth().also { it.topMargin = dp(8) })
            row.addView(right, LinearLayout.LayoutParams(0, -2, 1f).apply { leftMargin = dp(12) })
            content.addView(row, fullWidth().also { it.topMargin = dp(6) })
        } else {
            content.addView(stageView, fullWidth().also { it.topMargin = dp(6) })
            content.addView(reading, fullWidth().also { it.topMargin = dp(8) })
            reading.riseIn(1)
            content.addView(settings, fullWidth().also { it.topMargin = dp(10) })
            content.addView(help.withMargin(top = 8, bottom = 6))
        }
        if (nexusUi) maybeShowNexusOnboarding()
    }

    /** Nombre de rencontres éligibles avant la limite des huit nœuds. */
    private fun oracleHorizonTotal(matches: JSONArray): Int {
        var count = 0
        for (i in 0 until matches.length()) {
            val match = matches.optJSONObject(i) ?: continue
            if (matchStatus(match) == "En direct" || matchStatus(match) == "À venir") count++
        }
        return count
    }

    /** Première activation de Nexus : trois gestes, une seule fois. */
    private fun maybeShowNexusOnboarding() {
        val prefs = getSharedPreferences(THEME_PREFS, MODE_PRIVATE)
        if (prefs.getBoolean(NEXUS_ONBOARDING_KEY, false)) return
        prefs.edit().putBoolean(NEXUS_ONBOARDING_KEY, true).apply()
        AlertDialog.Builder(this)
            .setTitle("Nexus · trois gestes")
            .setMessage(
                "1. Glissez sur l'horizon, ou utilisez les flèches, pour changer de match.\n\n" +
                    "2. Touchez le prisme pour forger le coupon avec vos réglages.\n\n" +
                    "3. L'anneau gradué montre la part implicite du favori ; double-touchez un match pour ouvrir sa fiche."
            )
            .setPositiveButton("Forger") { _, _ -> }
            .show()
    }

    /** Actualisation sur place : la scène garde son animation et sa sélection. */
    private fun updateOracle(matches: JSONArray) {
        val orbit = oracleOrbit ?: return
        oraclePicks = oracleCandidates(matches)
        val nodes = oraclePicks.map(::oracleNode)
        orbit.setNodes(nodes)
        val index = oraclePicks.indexOfFirst { it.optString("I") == oracleSelectedId }.coerceAtLeast(0)
        orbit.selectedIndex = index
        oracleSelectedId = oraclePicks.getOrNull(index)?.optString("I")
        rememberOracleSelection(oracleSelectedId)
        warmOracleLogos(nodes)
        oracleStatusLabel?.text = oracleStatusText(matches)
        fillOracleReading()
    }

    private fun oracleSelect(index: Int) {
        val match = oraclePicks.getOrNull(index) ?: return
        oracleSelectedId = match.optString("I")
        rememberOracleSelection(oracleSelectedId)
        oracleOrbit?.selectedIndex = index
        fillOracleReading()
    }

    /** La sélection survit à un changement d'apparence et à un retour d'écran. */
    private fun rememberOracleSelection(id: String?) {
        getSharedPreferences(THEME_PREFS, MODE_PRIVATE).edit()
            .putString(ORACLE_SELECTION_KEY, id.orEmpty()).apply()
    }

    private fun savedOracleSelection(): String? =
        getSharedPreferences(THEME_PREFS, MODE_PRIVATE)
            .getString(ORACLE_SELECTION_KEY, null)?.takeIf { it.isNotBlank() }

    /** Carte « lecture » du match choisi dans l'orbite. */
    private fun fillOracleReading() {
        val reading = oracleReading ?: return
        reading.removeAllViews()
        val index = oraclePicks.indexOfFirst { it.optString("I") == oracleSelectedId }.coerceAtLeast(0)
        val match = oraclePicks.getOrNull(index) ?: return
        val realWorld = match.optBoolean("REAL")
        val pesWorld = match.optBoolean("PES")
        val segaWorld = match.optBoolean("SEGA")
        val status = matchStatus(match)
        val home = match.optString("O1", "Domicile")
        val away = match.optString("O2", "Extérieur")
        val league = leagueOf(match)

        val head = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        val horizonTotal = if (nexusUi) {
            feedCache?.let(::oracleHorizonTotal)?.takeIf { it > oraclePicks.size } ?: oraclePicks.size
        } else oraclePicks.size
        head.addView(label("${index + 1}/$horizonTotal · ${league.uppercase(java.util.Locale.FRENCH)}", 10f, MUTED, bold = true).apply {
            maxLines = 1
            ellipsize = android.text.TextUtils.TruncateAt.END
        }, LinearLayout.LayoutParams(0, -2, 1f))
        head.addView(statusPill(status), LinearLayout.LayoutParams(-2, -2).apply { leftMargin = dp(6) })
        reading.addView(head)

        val scoreline = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        scoreline.addView(teamBlock(home, feedLogoUrl(match, "O1IMG", "O1I", "logo_teams"), awaySide = false), LinearLayout.LayoutParams(0, -2, 1f))
        scoreline.addView(label(feedScoreText(match, status), 16f, WHITE, bold = true).apply {
            gravity = Gravity.CENTER
            setPadding(dp(10), dp(6), dp(10), dp(6))
        }, LinearLayout.LayoutParams(-2, -2))
        scoreline.addView(teamBlock(away, feedLogoUrl(match, "O2IMG", "O2I", "logo_teams"), awaySide = true), LinearLayout.LayoutParams(0, -2, 1f))
        reading.addView(scoreline, fullWidth().also { it.topMargin = dp(10) })

        val timing = listOf(kickoff(match.optLong("S", 0)), oracleCountdown(match)).filter(String::isNotBlank).joinToString(" · ")
        reading.addView(label(timing, 11f, MUTED).withMargin(top = 6))

        val shares = oracleImplied(match)
        val odds = oddsMap(match)
        if (shares != null) {
            reading.addView(OracleSplitBar(this, shares, intArrayOf(HOME_SIDE, DRAW_SIDE, AWAY_SIDE)),
                fullWidth().also { it.topMargin = dp(10) })
            reading.addView(label("1 ${oraclePercent(shares[0])} · X ${oraclePercent(shares[1])} · 2 ${oraclePercent(shares[2])} · selon les cotes", 11f, MUTED)
                .apply { fontFeatureSettings = "tnum" }.withMargin(top = 5))
            if (nexusUi) {
                val favoriteIndex = shares.indices.maxByOrNull { shares[it] } ?: 0
                val favoriteName = when (favoriteIndex) {
                    0 -> home
                    1 -> "Match nul"
                    else -> away
                }
                reading.addView(label(
                    "Favori : $favoriteName · ${oraclePercent(shares[favoriteIndex])} (marge retirée)",
                    12f, GRADIENT_END, bold = true
                ).apply { fontFeatureSettings = "tnum" }.withMargin(top = 6))
            }
        } else if (nexusUi) {
            reading.addView(label("Cotes indisponibles pour ce match : l'anneau du prisme reste vide.", 11f, MUTED)
                .withMargin(top = 8))
        }
        if (odds.isNotEmpty()) {
            val oddsRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
            listOf(1 to "1", 2 to "X", 3 to "2").forEach { (key, name) ->
                val value = odds[key] ?: "—"
                oddsRow.addView(label("$name $value", 12f, if (nexusUi) GRADIENT_START else MUTED, bold = true).apply {
                    fontFeatureSettings = "tnum"
                    setPadding(dp(8), dp(4), dp(8), dp(4))
                }, LinearLayout.LayoutParams(0, -2, 1f))
            }
            reading.addView(oddsRow, fullWidth().also { it.topMargin = dp(6) })
        }

        val actions = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        actions.addView(secondaryButton("‹") {
            if (oraclePicks.isNotEmpty()) oracleSelect((index - 1 + oraclePicks.size) % oraclePicks.size)
        }.apply { contentDescription = "Match précédent" }, LinearLayout.LayoutParams(dp(48), dp(48)))
        actions.addView(actionButton(if (nexusUi) "Lecture Nexus" else "Lecture Oracle") { showOracleMatch(match) },
            LinearLayout.LayoutParams(0, dp(48), 1f).apply { leftMargin = dp(6) })
        if (segaWorld) {
            actions.addView(secondaryButton("Analyser") { showSegaMatchDetail(match, includePrediction = true) },
                LinearLayout.LayoutParams(0, dp(48), 1f).apply { leftMargin = dp(6) })
        } else if (!pesWorld) {
            actions.addView(secondaryButton("Analyser") {
                if (realWorld) showRealMatchDetail(match, includePrediction = true) else requestMatchAnalysis(match)
            }, LinearLayout.LayoutParams(0, dp(48), 1f).apply { leftMargin = dp(6) })
        }
        actions.addView(secondaryButton("›") {
            if (oraclePicks.isNotEmpty()) oracleSelect((index + 1) % oraclePicks.size)
        }.apply { contentDescription = "Match suivant" }, LinearLayout.LayoutParams(dp(48), dp(48)).apply { leftMargin = dp(6) })
        reading.addView(actions, fullWidth().also { it.topMargin = dp(12) })
    }

    private fun oracleSettingsText(): String {
        val s = lastCouponSettings
        val count = s.optInt("count", 3).coerceIn(1, 10)
        if (isSegaWorld()) return "$count match${if (count > 1) "s" else ""} · SEGA Football — Réglages ›"
        val risk = when (s.optInt("risk_threshold", 55)) {
            70 -> "Super Safe 70 %"
            40 -> "Agressif 40 %"
            else -> "Safe 55 %"
        }
        val market = s.optString("market").ifBlank { "Jouables ≥1.50" }
        return "$count match${if (count > 1) "s" else ""} · $risk · $market — Réglages ›"
    }

    /** L'orbe reprend les derniers réglages du générateur, validés comme le formulaire. */
    private fun oracleGenerate() {
        if (isSegaWorld()) {
            val s = lastCouponSettings
            val payload = JSONObject()
                .put("world", "sega")
                .put("count", s.optInt("count", 3).coerceIn(1, 10))
                .put("market", s.optString("market"))
                .put("auto_type", s.optString("auto_type"))
                .put("sega_groups", s.optJSONArray("sega_groups") ?: JSONArray())
            val generation = contentGeneration
            val orbit = oracleOrbit
            val launch = {
                if (generation == contentGeneration && currentRoute == "oracle") {
                    lastCouponSettings = JSONObject(payload.toString())
                    generateSegaCoupon(payload)
                }
            }
            if (orbit == null) launch() else orbit.charge(launch)
            return
        }
        if (!hasSession()) {
            showLogin("Connectez-vous pour générer un coupon.")
            return
        }
        val s = lastCouponSettings
        val world = feedWorld
        val sameWorld = s.optString("world") == world
        val families = setOf("Toutes", "Penalty", "Highscore", "Rush", "Classic")
        val markets = setOf("Jouables ≥1.50", "Auto", "1X2", "Over / Under", "Pair / Impair", "Score exact",
            "Double chance", "Total individuel domicile", "Total individuel extérieur", "Les deux marquent", "Handicap")
        val autoTypes = setOf("Automatique (meilleure valeur)", "Vainqueur 1X2", "Double chance", "Total de buts",
            "Total individuel domicile", "Total individuel extérieur", "Pair / Impair", "Les deux marquent", "Handicap", "Score exact")
        val virtualEngine = s.optString("virtual_engine").takeIf { it in listOf("old", "auto", "oracxpred", "master", "pitch", "solana") } ?: "auto"
        val leagues = JSONArray()
        if (world == "real" && sameWorld) s.optJSONArray("leagues")?.let { saved ->
            for (i in 0 until saved.length()) saved.optString(i).trim().takeIf { it.isNotEmpty() }?.let { leagues.put(it) }
        }
        val payload = JSONObject()
            .put("league", if (world == "fifa" && sameWorld) s.optString("league").takeIf { it in families } ?: "Toutes" else "Toutes")
            .put("leagues", leagues)
            .put("market", s.optString("market").takeIf { it in markets } ?: "Jouables ≥1.50")
            .put("auto_type", s.optString("auto_type").takeIf { it in autoTypes } ?: "Automatique (meilleure valeur)")
            .put("count", s.optInt("count", 3).coerceIn(1, 10))
            .put("risk_threshold", s.optInt("risk_threshold", 55).takeIf { it in setOf(70, 55, 40) } ?: 55)
            .put("prediction_engine", when (world) { "real" -> "calibre"; "pes" -> "pes"; else -> virtualEngine })
            .put("world", world)
            .put("virtual_engine", virtualEngine)
        val generation = contentGeneration
        val orbit = oracleOrbit
        val launch = {
            if (generation == contentGeneration && currentRoute == "oracle") {
                lastCouponSettings = JSONObject(payload.toString())
                generateCoupon(payload)
            }
        }
        if (orbit == null) launch() else orbit.charge(launch)
    }

    /** Lecture d'un match : bandeau aux couleurs des camps et anneau des cotes. */
    private fun showOracleMatch(match: JSONObject) {
        val id = match.optString("I")
        updateNavActive("oracle-match")
        noteScreen("oracle-match:$id") { showOracleMatch(match) }
        clearContent()
        showPullHint(0f)
        val realWorld = match.optBoolean("REAL")
        val pesWorld = match.optBoolean("PES")
        val segaWorld = match.optBoolean("SEGA")
        val status = matchStatus(match)
        val home = match.optString("O1", "Domicile")
        val away = match.optString("O2", "Extérieur")
        val league = leagueOf(match)

        val hero = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            minimumHeight = dp(200)
            setPadding(dp(16), dp(16), dp(16), dp(16))
            background = OracleHeroDrawable(PANEL, LINE, HOME_SIDE, AWAY_SIDE, GRADIENT_START, GRADIENT_END, dp(20).toFloat())
        }
        val leagueRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER }
        leagueRow.addView(logoView(feedLogoUrl(match, "CHIMG", "LI", "logo_leagues"), league, 18), LinearLayout.LayoutParams(dp(18), dp(18)))
        leagueRow.addView(label(league.uppercase(java.util.Locale.FRENCH), 10f, MUTED, bold = true).apply {
            setPadding(dp(6), 0, 0, 0)
            maxLines = 1
            ellipsize = android.text.TextUtils.TruncateAt.END
        })
        leagueRow.addView(worldPill(realWorld, pesWorld, segaWorld), LinearLayout.LayoutParams(-2, -2).apply { leftMargin = dp(6) })
        hero.addView(leagueRow, fullWidth())

        fun side(name: String, url: String): LinearLayout = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            addView(logoView(url, name, 56), LinearLayout.LayoutParams(dp(56), dp(56)))
            addView(label(name, 13f, WHITE, bold = true).apply {
                gravity = Gravity.CENTER
                maxLines = 2
                ellipsize = android.text.TextUtils.TruncateAt.END
            }, fullWidth().also { it.topMargin = dp(8) })
        }
        val duel = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        duel.addView(side(home, feedLogoUrl(match, "O1IMG", "O1I", "logo_teams")), LinearLayout.LayoutParams(0, -2, 1f))
        val middle = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            addView(label(feedScoreText(match, status), 24f, WHITE, bold = true).apply { gravity = Gravity.CENTER })
            addView(statusPill(status), LinearLayout.LayoutParams(-2, -2).apply { topMargin = dp(6); gravity = Gravity.CENTER_HORIZONTAL })
        }
        duel.addView(middle, LinearLayout.LayoutParams(-2, -2).apply { leftMargin = dp(8); rightMargin = dp(8) })
        duel.addView(side(away, feedLogoUrl(match, "O2IMG", "O2I", "logo_teams")), LinearLayout.LayoutParams(0, -2, 1f))
        hero.addView(duel, fullWidth().also { it.topMargin = dp(16) })
        val timing = listOf(kickoff(match.optLong("S", 0)), oracleCountdown(match)).filter(String::isNotBlank).joinToString(" · ")
        hero.addView(label(timing, 11f, MUTED).apply { gravity = Gravity.CENTER }, fullWidth().also { it.topMargin = dp(12) })
        content.addView(hero, fullWidth())
        hero.riseIn(0)

        val shares = oracleImplied(match)
        if (shares != null) {
            val card = cardColumn()
            card.addView(label("LECTURE DES COTES", 11f, LIME, bold = true).apply { letterSpacing = 0.12f })
            val best = shares.indices.maxByOrNull { shares[it] } ?: 0
            val bestName = when (best) { 0 -> home; 1 -> "Match nul"; else -> away }
            val ring = OracleRingView(this, shares, intArrayOf(HOME_SIDE, DRAW_SIDE, AWAY_SIDE), LINE, WHITE, MUTED, bestName)
            card.addView(ring, LinearLayout.LayoutParams(-2, -2).apply { gravity = Gravity.CENTER_HORIZONTAL; topMargin = dp(10) })
            val legend = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
            listOf(Triple("1 · $home", shares[0], HOME_SIDE), Triple("X · Nul", shares[1], DRAW_SIDE), Triple("2 · $away", shares[2], AWAY_SIDE))
                .forEachIndexed { i, (name, value, color) ->
                    val cell = LinearLayout(this).apply {
                        orientation = LinearLayout.VERTICAL
                        gravity = Gravity.CENTER_HORIZONTAL
                        setPadding(dp(4), dp(8), dp(4), dp(8))
                        background = softBox(10)
                    }
                    cell.addView(View(this).apply { background = roundedFill(color, 999) }, LinearLayout.LayoutParams(dp(18), dp(4)))
                    cell.addView(label(oraclePercent(value), 15f, WHITE, bold = true).apply { gravity = Gravity.CENTER }, fullWidth().also { it.topMargin = dp(5) })
                    cell.addView(label(name, 10f, MUTED).apply {
                        gravity = Gravity.CENTER
                        maxLines = 1
                        ellipsize = android.text.TextUtils.TruncateAt.END
                    }, fullWidth())
                    legend.addView(cell, LinearLayout.LayoutParams(0, -2, 1f).apply { if (i > 0) leftMargin = dp(6) })
                }
            card.addView(legend, fullWidth().also { it.topMargin = dp(12) })
            card.addView(label("Probabilités déduites des cotes 1X2 du flux, marge du bookmaker retirée. Ce n'est pas une prédiction d'un moteur : pour celle-ci, lancez l'analyse ou générez un coupon.", 11f, MUTED).withMargin(top = 10))
            content.addView(card, fullWidth().also { it.topMargin = dp(12) })
            card.riseIn(1)
        } else {
            content.addView(messageCard("Les cotes 1X2 de ce match ne sont pas disponibles dans le flux."), fullWidth().also { it.topMargin = dp(12) })
        }

        when {
            segaWorld -> {
                val actions = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
                actions.addView(actionButton("Pronostic IA →") { showSegaMatchDetail(match, includePrediction = true) }, LinearLayout.LayoutParams(0, dp(48), 1f))
                actions.addView(secondaryButton("Détails") { showSegaMatchDetail(match, includePrediction = false) }, LinearLayout.LayoutParams(0, dp(48), 1f).apply { leftMargin = dp(8) })
                content.addView(actions, fullWidth().also { it.topMargin = dp(12) })
            }
            pesWorld -> content.addView(label("Cotes du flux · probabilités Solana PES dans le coupon.", 12f, MUTED).withMargin(top = 12))
            realWorld -> {
                val actions = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
                actions.addView(actionButton("Analyser ce match") { showRealMatchDetail(match, includePrediction = true) }, LinearLayout.LayoutParams(0, dp(48), 1f))
                actions.addView(secondaryButton("Détails") { showRealMatchDetail(match, includePrediction = false) }, LinearLayout.LayoutParams(0, dp(48), 1f).apply { leftMargin = dp(8) })
                content.addView(actions, fullWidth().also { it.topMargin = dp(12) })
            }
            else -> {
                val actions = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
                actions.addView(actionButton("Analyser ce match") { requestMatchAnalysis(match) }, LinearLayout.LayoutParams(0, dp(48), 1f))
                actions.addView(secondaryButton("Détails") { showMatchDetail(match) }, LinearLayout.LayoutParams(0, dp(48), 1f).apply { leftMargin = dp(8) })
                content.addView(actions, fullWidth().also { it.topMargin = dp(12) })
            }
        }
        content.addView(secondaryButton("Retour") { restorePreviousScreen() }, fullWidth().also { it.topMargin = dp(10) })
    }

    /** Ligne de la liste « Matchs » en thème Oracle : heure, rail, carte. */
    private fun oracleTimelineRow(match: JSONObject): View {
        val status = matchStatus(match)
        val realWorld = match.optBoolean("REAL")
        val pesWorld = match.optBoolean("PES")
        val segaWorld = match.optBoolean("SEGA")
        val home = match.optString("O1", "Domicile")
        val away = match.optString("O2", "Extérieur")
        val league = leagueOf(match)
        // Nexus garde le parcours d'Oracle mais avec son propre rail : or pour
        // les repères, teal pour le direct.
        val hubAccent = if (nexusUi) GRADIENT_START else LIME
        val hubLive = if (nexusUi) GRADIENT_END else LIVE_TEXT
        val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }

        val timeColumn = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.END
            setPadding(0, dp(14), dp(4), 0)
        }
        val start = match.optLong("S", 0)
        val timeText = when (status) {
            "En direct" -> "DIRECT"
            "Terminé" -> "FIN"
            else -> if (start > 0) oracleClock(start * 1000) else "—"
        }
        timeColumn.addView(label(timeText, 13f, if (status == "En direct") hubLive else WHITE, bold = true).apply { gravity = Gravity.END }, fullWidth())
        if (status == "À venir") oracleCountdown(match).takeIf(String::isNotBlank)?.let {
            timeColumn.addView(label(it, 10f, MUTED).apply { gravity = Gravity.END }, fullWidth())
        }
        row.addView(timeColumn, LinearLayout.LayoutParams(dp(56), -2))

        val railState = when (status) {
            "En direct" -> OracleRailView.STATE_LIVE
            "Terminé" -> OracleRailView.STATE_FINISHED
            else -> OracleRailView.STATE_UPCOMING
        }
        row.addView(OracleRailView(this, railState, LINE, hubAccent, hubLive, MUTED, NAVY),
            LinearLayout.LayoutParams(dp(18), -1))

        val wrapper = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(4), 0, 0, dp(10))
        }
        val card = (if (nexusUi) nexusCardColumn() else cardColumn()).apply { setPadding(dp(12), dp(10), dp(12), dp(12)) }
        val head = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        head.addView(logoView(feedLogoUrl(match, "CHIMG", "LI", "logo_leagues"), league, 16), LinearLayout.LayoutParams(dp(16), dp(16)))
        head.addView(label(league.uppercase(java.util.Locale.FRENCH), 9f, MUTED, bold = true).apply {
            setPadding(dp(6), 0, 0, 0)
            maxLines = 1
            ellipsize = android.text.TextUtils.TruncateAt.END
        }, LinearLayout.LayoutParams(0, -2, 1f))
        head.addView(worldPill(realWorld, pesWorld, segaWorld), LinearLayout.LayoutParams(-2, -2).apply { leftMargin = dp(6) })
        card.addView(head)

        val score = feedScoreText(match, status)
        val parts = score.split(":").map(String::trim)
        val homeGoals = if (parts.size == 2) parts[0] else ""
        val awayGoals = if (parts.size == 2) parts[1] else ""
        fun teamLine(name: String, url: String, goals: String): LinearLayout = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            addView(logoView(url, name, 22), LinearLayout.LayoutParams(dp(22), dp(22)))
            addView(label(name, 14f, WHITE, bold = true).apply {
                setPadding(dp(8), 0, dp(6), 0)
                maxLines = 1
                ellipsize = android.text.TextUtils.TruncateAt.END
            }, LinearLayout.LayoutParams(0, -2, 1f))
            if (goals.isNotBlank()) addView(label(goals, 15f, if (status == "En direct") hubLive else WHITE, bold = true).apply { fontFeatureSettings = "tnum" })
        }
        card.addView(teamLine(home, feedLogoUrl(match, "O1IMG", "O1I", "logo_teams"), homeGoals), fullWidth().also { it.topMargin = dp(9) })
        card.addView(teamLine(away, feedLogoUrl(match, "O2IMG", "O2I", "logo_teams"), awayGoals), fullWidth().also { it.topMargin = dp(6) })

        val shares = oracleImplied(match)
        val odds = oddsMap(match)
        if (shares != null) {
            card.addView(OracleSplitBar(this, shares, intArrayOf(HOME_SIDE, DRAW_SIDE, AWAY_SIDE)), fullWidth().also { it.topMargin = dp(10) })
        }
        if (odds.isNotEmpty()) {
            card.addView(label(listOf(1 to "1", 2 to "X", 3 to "2").joinToString("   ") { (key, name) -> "$name ${odds[key] ?: "—"}" },
                11f, if (nexusUi) GRADIENT_START else MUTED, bold = true).apply { fontFeatureSettings = "tnum" }.withMargin(top = 6))
        }
        card.isClickable = true
        card.isFocusable = true
        card.contentDescription = "Match $home contre $away, $league, $status. Ouvrir la lecture ${if (nexusUi) "Nexus" else "Oracle"}."
        card.setOnClickListener { showOracleMatch(match) }
        card.tactile(0.985f)
        wrapper.addView(card, fullWidth())
        row.addView(wrapper, LinearLayout.LayoutParams(0, -2, 1f))
        return row
    }

    private fun showMatches(load: Boolean, force: Boolean = false, silent: Boolean = false) {
        updateNavActive("home")
        if (!silent) {
            noteScreen("home") { showMatches(load = true) }
            clearContent()
        }
        showPullHint(0f)
        if (!load) return
        // Un flux lu récemment s'affiche immédiatement : revenir en arrière ne
        // redemande plus le réseau.
        val cached = if (force) null else feedCache?.takeIf { isFresh(feedCacheAt, FEED_CACHE_MS) }
        if (cached != null) {
            renderFeed(cached, feedCacheStale, animateEntry = !silent)
            return
        }
        if (silent) {
            refreshFeedSilently()
            return
        }
        // Démarrage à froid : la liste de la session précédente se pose tout de
        // suite, puis la version fraîche la remplace en silence. Sans elle,
        // l'écran restait sur « Chargement du flux… » le temps du réseau.
        val restored = if (feedCache == null) readFeedDiskCache() else null
        if (restored != null) {
            feedCache = restored.first
            feedCacheAt = restored.second
            feedCacheStale = true
            renderFeed(restored.first, true, animateEntry = true)
            refreshFeedSilently()
            return
        }
        sectionTitle("Matchs en direct", feedWorldSubtitle())
        addWorldSwitch()
        content.addView(label("Chargement du flux…", 14f, MUTED).withMargin(top = 14))
        val generation = contentGeneration
        val loadWorld = feedWorld
        request("Chargement des matchs…", { feedResult(loadWorld) }) { result ->
            if (generation != contentGeneration) return@request
            val json = result.jsonOrNull()
            if (!result.ok || json == null || !json.optBoolean("Success")) {
                clearContent()
                sectionTitle("Matchs en direct", feedWorldSubtitle())
                addWorldSwitch()
                content.addView(messageCard(result.errorMessage("Le flux de matchs est indisponible.")))
                content.addView(secondaryButton("Réessayer") { showMatches(true, force = true) }, fullWidth().also { it.topMargin = dp(10) })
                return@request
            }
            val matches = json.optJSONArray("Value") ?: JSONArray()
            feedCache = matches
            feedCacheAt = System.currentTimeMillis()
            feedCacheStale = json.optBoolean("stale")
            writeFeedDiskCache(matches, feedCacheAt)
            renderFeed(matches, feedCacheStale, animateEntry = true)
        }
    }

    /** Dernière liste connue, gardée hors de la mémoire du processus. */
    private fun writeFeedDiskCache(matches: JSONArray, at: Long) {
        if (matches.length() == 0) return
        val payload = matches.toString()
        executor.execute {
            runCatching {
                feedCacheFile()
                    .writeText(at.toString() + "\n" + payload)
            }
        }
    }

    private fun readFeedDiskCache(): Pair<JSONArray, Long>? = runCatching {
        val file = feedCacheFile()
        if (!file.exists()) return null
        val text = file.readText()
        val split = text.indexOf('\n')
        if (split <= 0) return null
        val at = text.substring(0, split).toLongOrNull() ?: return null
        if (System.currentTimeMillis() - at > FEED_DISK_CACHE_MS) return null
        val matches = runCatching { JSONArray(text.substring(split + 1)) }.getOrNull()
            ?.takeIf { it.length() > 0 } ?: return null
        matches to at
    }.getOrNull()

    /** Recharge le flux sans écran d'attente : le geste de tirage et le
     *  rafraîchissement automatique reprennent le contenu affiché. */
    private fun refreshFeedSilently() {
        if (feedSilentInFlight) {
            pullBusy = false
            showPullHint(0f)
            return
        }
        feedSilentInFlight = true
        realFeedComposeView?.setRefreshing(true)
        feedStatusLabel?.text = "Actualisation…"
        val generation = contentGeneration
        val refreshWorld = feedWorld
        executor.execute {
            val result = runCatching { feedResult(refreshWorld) }
                .getOrElse { ApiResult(false, 0, "", it.message ?: "Erreur réseau") }
            mainHandler.post {
                feedSilentInFlight = false
                realFeedComposeView?.setRefreshing(false)
                if (generation != contentGeneration) return@post
                if (result.status == 401 && hasSession()) {
                    expireSession()
                    return@post
                }
                val json = result.jsonOrNull()
                if (!result.ok || json == null || !json.optBoolean("Success")) {
                    // Une actualisation qui échoue en silence donne l'impression
                    // que le geste n'a rien déclenché.
                    pullBusy = false
                    showPullHint(0f)
                    flashPullHint("Actualisation impossible")
                    feedStatusLabel?.text = feedUpdatedLabel(feedCacheStale, feedCache?.length() ?: 0)
                    return@post
                }
                val matches = json.optJSONArray("Value") ?: JSONArray()
                feedCache = matches
                feedCacheAt = System.currentTimeMillis()
                feedCacheStale = json.optBoolean("stale")
                writeFeedDiskCache(matches, feedCacheAt)
                renderFeed(matches, feedCacheStale)
            }
        }
    }

    /** Pastille affichée pendant le tirage, puis pendant le chargement. */
    private fun showPullHint(fraction: Float) {
        val hint = pullHint ?: return
        if (fraction <= 0f) {
            if (!pullBusy) hint.alpha = 0f
            return
        }
        // Visible dès les premiers pixels : sans ce plancher, le geste semble
        // ne rien faire tant qu'on n'a pas tiré la moitié de l'écran.
        hint.alpha = 0.45f + 0.55f * fraction.coerceIn(0f, 1f)
        hint.text = if (fraction >= PULL_TRIGGER_FRACTION) "Relâchez pour actualiser" else "Tirez pour actualiser"
    }

    /** Message bref sur la pastille, pour les issues sans nouveau contenu. */
    private fun flashPullHint(text: String) {
        val hint = pullHint ?: return
        hint.text = text
        hint.alpha = 1f
        feedRefreshHandler.postDelayed({ if (!pullBusy && hint.text == text) hint.alpha = 0f }, 1800)
    }

    private fun scheduleFeedAutoRefresh() {
        feedAutoRunnable?.let { feedRefreshHandler.removeCallbacks(it) }
        val generation = contentGeneration
        val runnable = object : Runnable {
            override fun run() {
                if (generation != contentGeneration || currentRoute != "home") return
                if (feedAutoAllowed?.invoke() == true) {
                    showMatches(load = true, force = true, silent = true)
                    return
                }
                feedRefreshHandler.postDelayed(this, FEED_AUTO_REFRESH_MS)
            }
        }
        feedAutoRunnable = runnable
        feedRefreshHandler.postDelayed(runnable, FEED_AUTO_REFRESH_MS)
    }

    private fun feedUpdatedLabel(stale: Boolean, count: Int): String {
        val time = java.text.SimpleDateFormat("HH:mm", java.util.Locale.getDefault()).format(java.util.Date(feedCacheAt))
        return if (stale) "Flux en cache · actualisé à $time" else "$count matchs · actualisé à $time"
    }

    /** Signe de vie toutes les minutes : le serveur en déduit le temps d'usage. */
    private fun startPresencePulse() {
        if (!presenceForeground || presenceRunnable != null || !hasSession()) return
        val runnable = object : Runnable {
            override fun run() {
                presenceHandler.postDelayed(this, PRESENCE_PULSE_MS)
                sendPresencePulse()
            }
        }
        presenceRunnable = runnable
        sendPresencePulse()
        presenceHandler.postDelayed(runnable, PRESENCE_PULSE_MS)
    }

    private fun stopPresencePulse() {
        presenceRunnable?.let { presenceHandler.removeCallbacks(it) }
        presenceRunnable = null
    }

    private fun sendPresencePulse() {
        presenceExecutor.execute {
            runCatching { api.post("/api/activity/pulse", JSONObject().put("platform", "app")) }
        }
    }

    private fun trialBanner(): LinearLayout = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        setPadding(dp(15), dp(13), dp(15), dp(13))
        background = GradientDrawable().apply {
            setColor(SOFT_PURPLE)
            cornerRadius = dp(14).toFloat()
            setStroke(dp(1), LINE)
        }
        isClickable = true
        isFocusable = true
        contentDescription = "$TRIAL_FEED_TITLE. $TRIAL_FEED_HINT"
        setOnClickListener { useFreeTrial() }
        addView(label(TRIAL_FEED_TITLE, 14f, ACCENT_DARK, bold = true))
        addView(label(TRIAL_FEED_HINT, 12f, MUTED).withMargin(top = 4))
    }

    /** L'essai ne s'active qu'à la confirmation sur un match : le bandeau fait
     *  ce pas-là au lieu de laisser l'utilisateur le recomposer à la main. */
    private fun useFreeTrial() {
        val match = currentMatches.optJSONObject(0)
        if (match == null) {
            Toast.makeText(this, "Aucun match dans le flux pour l'instant : réessayez quand la liste est chargée.", Toast.LENGTH_LONG).show()
            return
        }
        requestMatchAnalysis(match)
    }

    /** Le rôle du compte arrive souvent après le premier rendu du flux : on
     *  complète l'en-tête sur place plutôt que de reconstruire la liste, ce
     *  qui rejouerait l'entrée et perdrait la position de lecture. */
    private fun applyRoleToFeedChrome() {
        if (currentRoute != "home") return
        val toolbar = feedToolbar ?: return
        if (toolbar.parent == null) return
        if (isAdminAccount && toolbar.childCount == 1) {
            toolbar.addView(secondaryButton("Admin") { showAdminMenu() }, LinearLayout.LayoutParams(-2, dp(46)))
        }
        val host = toolbar.parent as? LinearLayout ?: return
        if (trialPredictionAvailable && !isAdminAccount && feedTrialBanner == null) {
            val banner = trialBanner()
            feedTrialBanner = banner
            banner.riseIn()
            host.addView(banner, host.indexOfChild(toolbar) + 1, fullWidth().also { it.bottomMargin = dp(12) })
        }
    }

    /** Le flux reste commun : seule cette branche de présentation est Compose.
     * Aucun changement de collecte, de cache ou de moteur pour FIFA/PES. */
    private fun renderRealComposeFeed(matches: JSONArray, stale: Boolean) {
        pullBusy = false
        feedPulling = false
        showPullHint(0f)
        if (realFeedComposeView == null) {
            clearContent()
            feedChunks = 1
            feedScroll?.scrollTo(0, 0)
            feedAtTop = true
            tutorialAnchors["feed.title"] = sectionTitle("Matchs", feedWorldSubtitle())
            addWorldSwitch()
            val toolbar = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
            }
            feedStatusLabel = label(feedUpdatedLabel(stale, matches.length()), 12f, MUTED)
            toolbar.addView(feedStatusLabel, LinearLayout.LayoutParams(0, -2, 1f))
            if (isAdminAccount) toolbar.addView(
                secondaryButton("Admin") { showAdminMenu() }, LinearLayout.LayoutParams(-2, dp(46)),
            )
            feedToolbar = toolbar
            content.addView(toolbar, fullWidth().also { it.bottomMargin = dp(12) })
            if (trialPredictionAvailable && !isAdminAccount) {
                feedTrialBanner = trialBanner().also {
                    content.addView(it, fullWidth().also { params -> params.bottomMargin = dp(12) })
                }
            }
            val host = FrameLayout(this)
            // Le tutoriel attend une View : ce repère transparent suit les
            // coordonnées du premier tableau Compose, sans intercepter le toucher.
            val firstCardAnchor = View(this).apply {
                alpha = 0f
                importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
            }
            val compose = RealFeedComposeView(
                context = this,
                colors = RealFeedColors(PANEL, SOFT, WHITE, MUTED, LINE, LIME, PANEL, LIVE_TEXT, LIVE_BG),
                createFilterButton = {
                    filterButton {
                        val rows = (0 until currentMatches.length()).mapNotNull { currentMatches.optJSONObject(it) }
                        openFilterSheet(rows.map(::sportOf).distinct().sorted(), rows.map(::leagueOf).distinct().sorted())
                    }
                },
                createLogo = { url, name, size -> logoView(url, name, size) },
                onStatus = { index ->
                    feedStatusFilter = index.coerceIn(0, 3)
                    feedChunks = 1
                    updateFilterButton()
                    feedRenderList?.invoke()
                },
                onRefresh = {
                    if (!feedSilentInFlight) showMatches(load = true, force = true, silent = true)
                },
                onResetFilters = {
                    feedSportFilter = null
                    feedStatusFilter = 0
                    feedLeagueFilter = emptySet()
                    feedChunks = 1
                    updateFilterButton()
                    feedRenderList?.invoke()
                },
                onAnalyze = { key -> realFeedFixtureLookup[key]?.let { showRealMatchDetail(it, includePrediction = true) } },
                onDetails = { key -> realFeedFixtureLookup[key]?.let { showRealMatchDetail(it, includePrediction = false) } },
                onLoadMore = {
                    if (feedChunks * FEED_PAGE_SIZE < feedFilteredCount) {
                        feedChunks++
                        feedRenderList?.invoke()
                    }
                },
                onFirstCardBounds = { bounds ->
                    val params = firstCardAnchor.layoutParams as? FrameLayout.LayoutParams
                    if (params == null || params.width != bounds.width() || params.height != bounds.height() ||
                        params.leftMargin != bounds.left || params.topMargin != bounds.top) {
                        firstCardAnchor.layoutParams = FrameLayout.LayoutParams(bounds.width(), bounds.height()).apply {
                            leftMargin = bounds.left
                            topMargin = bounds.top
                        }
                    }
                },
            ).apply { id = View.generateViewId() }
            realFeedComposeView = compose
            host.addView(compose, FrameLayout.LayoutParams(-1, -2))
            host.addView(firstCardAnchor, FrameLayout.LayoutParams(1, 1))
            content.addView(host, fullWidth())
            // Ce repère reste dans le même hôte lors des filtres et actualisations.
            firstCardAnchor.tag = "compose.first.card"
            feedRenderList = {
                updateRealComposeList()
                if (feedFilteredCount == 0) tutorialAnchors.remove("feed.card")
                else tutorialAnchors["feed.card"] = firstCardAnchor
            }
        }
        currentMatches = matches
        preloadVisibleLogos(matches)
        feedLeagueLogos = (0 until matches.length()).mapNotNull { matches.optJSONObject(it) }
            .associate { leagueOf(it) to feedLogoUrl(it, "CHIMG", "LI", "logo_leagues") }
        feedStatusLabel?.text = feedUpdatedLabel(stale, matches.length())
        feedRenderList?.invoke()
        feedAutoAllowed = {
            currentMatches.length() > 0 && feedAtTop && !feedPulling &&
                feedSportFilter == null && feedStatusFilter == 0 && feedLeagueFilter.isEmpty() && feedChunks == 1
        }
        scheduleFeedAutoRefresh()
        consumePendingTutorial()
    }

    private fun updateRealComposeList() {
        val view = realFeedComposeView ?: return
        val filtered = ArrayList<Pair<String, JSONObject>>()
        val counts = IntArray(4)
        val occurrences = HashMap<String, Int>()
        for (i in 0 until currentMatches.length()) {
            val match = currentMatches.optJSONObject(i) ?: continue
            // Identité de la rencontre, jamais sa position ni son score courant.
            // Le JSON évite les collisions de séparateurs dans les noms.
            val identity = JSONArray(listOf(
                match.optString("I"), match.optString("LI"), leagueOf(match), match.optLong("S", 0),
                match.optString("O1I"), match.optString("O2I"), match.optString("O1"), match.optString("O2"),
            )).toString()
            val occurrence = occurrences[identity] ?: 0
            occurrences[identity] = occurrence + 1
            // Comptage avant filtres : un critère ne renumérote pas les doublons.
            if (feedSportFilter != null && sportOf(match) != feedSportFilter) continue
            if (feedLeagueFilter.isNotEmpty() && leagueOf(match) !in feedLeagueFilter) continue
            val status = matchStatus(match)
            counts[0]++
            val statusIndex = when (status) { "En direct" -> 1; "À venir" -> 2; else -> 3 }
            counts[statusIndex]++
            when (feedStatusFilter) {
                1 -> if (status != "En direct") continue
                2 -> if (status != "À venir") continue
                3 -> if (status != "Terminé") continue
            }
            filtered.add("$identity:$occurrence" to match)
        }
        feedFilteredCount = filtered.size
        val page = filtered.take(feedChunks * FEED_PAGE_SIZE)
        realFeedFixtureLookup = page.toMap()
        view.submit(RealFeedPresentation(
            fixtures = page.map { (key, match) ->
                val status = matchStatus(match)
                val odds = oddsMap(match)
                RealFeedFixture(
                    key, match.optString("O1", "Domicile"), match.optString("O2", "Extérieur"),
                    "${leagueOf(match)} · ${sportOf(match)}", kickoff(match.optLong("S", 0)),
                    status, feedScoreText(match, status),
                    feedLogoUrl(match, "O1IMG", "O1I", "logo_teams"),
                    feedLogoUrl(match, "O2IMG", "O2I", "logo_teams"),
                    listOf(1, 2, 3).map { odds[it] ?: "—" },
                )
            },
            total = filtered.size,
            selectedStatus = feedStatusFilter,
            statusCounts = counts.toList(),
            refreshing = feedSilentInFlight,
            filtersActive = activeFilterCount() > 0,
            sourceEmpty = currentMatches.length() == 0,
        ))
    }

    private fun renderFeed(matches: JSONArray, stale: Boolean, animateEntry: Boolean = false) {
        if (composeRealUi && feedWorld == "real") {
            renderRealComposeFeed(matches, stale)
            return
        }
        clearContent()
        pullBusy = false
        feedPulling = false
        feedChunks = 1
        showPullHint(0f)
        // La liste est reconstruite : on la remet en tête plutôt que de laisser
        // le ScrollView conserver un décalage hérité du contenu précédent.
        feedScroll?.scrollTo(0, 0)
        feedAtTop = true
        tutorialAnchors["feed.title"] = sectionTitle("Matchs en direct", feedWorldSubtitle())
        addWorldSwitch()
        currentMatches = matches
        preloadVisibleLogos(matches)
        val toolbar = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        // Plus de bouton : on tire la liste vers le bas, ou elle se rafraîchit
        // seule quand elle est en vue par défaut. L'heure témoigne du passage.
        feedStatusLabel = label(feedUpdatedLabel(stale, matches.length()), 12f, MUTED)
        toolbar.addView(feedStatusLabel, LinearLayout.LayoutParams(0, -2, 1f))
        if (isAdminAccount) toolbar.addView(secondaryButton("Admin") { showAdminMenu() }, LinearLayout.LayoutParams(-2, dp(46)))
        feedToolbar = toolbar
        content.addView(toolbar, fullWidth().also { it.bottomMargin = dp(12) })
        if (trialPredictionAvailable && !isAdminAccount) {
            val banner = trialBanner()
            feedTrialBanner = banner
            content.addView(banner, fullWidth().also { it.bottomMargin = dp(12) })
        }
        val leagues = (0 until matches.length()).mapNotNull { matches.optJSONObject(it)?.let(::leagueOf) }.distinct().sorted()
        val sports = (0 until matches.length()).mapNotNull { matches.optJSONObject(it)?.let(::sportOf) }.distinct().sorted()
        val logos = LinkedHashMap<String, String>()
        for (i in 0 until matches.length()) {
            val match = matches.optJSONObject(i) ?: continue
            val league = leagueOf(match)
            if (league !in logos) logos[league] = feedLogoUrl(match, "CHIMG", "LI", "logo_leagues")
        }
        feedLeagueLogos = logos
        content.addView(filterButton { openFilterSheet(sports, leagues) }, fullWidth().also { it.topMargin = dp(10); it.bottomMargin = dp(8) })
        if (feedWorld == "sega") {
            val tabs = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                setPadding(dp(4), dp(4), dp(4), dp(4))
                background = softBox(999)
            }
            val specs = listOf(0 to "Tous", 1 to "En direct", 2 to "À venir")
            val tabViews = ArrayList<TextView>()
            fun paintTabs() {
                specs.forEachIndexed { index, (value, text) ->
                    val on = feedStatusFilter == value
                    val view = tabViews.getOrNull(index) ?: return@forEachIndexed
                    view.text = text
                    view.setTextColor(if (on) SEGA_INK else MUTED)
                    view.background = if (on) roundedFill(SEGA_ACCENT, 999) else GradientDrawable()
                }
            }
            specs.forEachIndexed { index, (value, text) ->
                val view = label(text, 12f, MUTED, bold = true).apply {
                    gravity = Gravity.CENTER
                    setPadding(dp(6), dp(9), dp(6), dp(9))
                    isClickable = true
                    isFocusable = true
                    setOnClickListener {
                        feedStatusFilter = value
                        paintTabs()
                        feedRenderList?.invoke()
                    }
                }
                tabViews.add(view)
                tabs.addView(view, LinearLayout.LayoutParams(0, -2, 1f).apply { if (index > 0) leftMargin = dp(4) })
            }
            paintTabs()
            content.addView(tabs, fullWidth().also { it.bottomMargin = dp(8) })
        }
        val list = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        content.addView(list, fullWidth())
        // La cascade ne joue qu'à l'ouverture de l'écran : un simple filtre,
        // un rafraîchissement silencieux ou « voir plus » ne la rejouent pas.
        var cascadePending = animateEntry
        fun renderFiltered() {
            val cascade = cascadePending
            cascadePending = false
            var order = 0
            list.removeAllViews()
            val filtered = ArrayList<JSONObject>()
            for (i in 0 until matches.length()) {
                val match = matches.optJSONObject(i) ?: continue
                if (feedSportFilter != null && sportOf(match) != feedSportFilter) continue
                if (feedLeagueFilter.isNotEmpty() && leagueOf(match) !in feedLeagueFilter) continue
                val status = matchStatus(match)
                when (feedStatusFilter) {
                    1 -> if (status != "En direct") continue
                    2 -> if (status != "À venir") continue
                    3 -> if (status != "Terminé") continue
                }
                filtered.add(match)
            }
            feedFilteredCount = filtered.size
            val pageItems = filtered.take(feedChunks * FEED_PAGE_SIZE)
            if (hubUi) {
                // Disposition Oracle ou Nexus : ligne du temps continue, rail à gauche.
                pageItems.forEach { match ->
                    val row = oracleTimelineRow(match)
                    if (cascade) row.riseIn(order++)
                    list.addView(row, fullWidth())
                }
            } else if (isWideLayout && resources.configuration.fontScale <= 1.3f) {
                pageItems.chunked(2).forEach { pair ->
                    val row = LinearLayout(this@MainActivity).apply {
                        orientation = LinearLayout.HORIZONTAL
                    }
                    pair.forEachIndexed { index, match ->
                        row.addView(matchCard(match), LinearLayout.LayoutParams(0, -2, 1f).apply {
                            if (index > 0) leftMargin = dp(11)
                        })
                    }
                    if (pair.size == 1) {
                        row.addView(View(this@MainActivity), LinearLayout.LayoutParams(0, -2, 1f).apply { leftMargin = dp(11) })
                    }
                    if (cascade) row.riseIn(order++)
                    list.addView(row, fullWidth().also { it.bottomMargin = dp(11) })
                }
            } else {
                pageItems.forEach { match ->
                    val card = matchCard(match)
                    if (cascade) card.riseIn(order++)
                    list.addView(card, fullWidth().also { it.bottomMargin = dp(11) })
                }
            }
            if (filtered.isEmpty()) list.addView(messageCard(
                if (feedWorld == "sega") {
                    if (matches.length() == 0) SegaEngine.NO_GAMES_MESSAGE else "Aucun match dans ce filtre."
                } else "Aucun match ne correspond aux filtres."
            ))
            if (filtered.isEmpty()) tutorialAnchors.remove("feed.card")
            else tutorialAnchors["feed.card"] = list.getChildAt(0)
        }
        feedRenderList = { renderFiltered() }
        renderFiltered()
        // Le re-rendu automatique ne doit jamais effacer un filtre ou une
        // position de lecture : il n'a lieu qu'en vue par défaut, en haut, et
        // tant que la liste n'a pas été allongée par le défilement.
        feedAutoAllowed = {
            matches.length() > 0 && feedAtTop && !feedPulling &&
                feedSportFilter == null && feedStatusFilter == 0 && feedLeagueFilter.isEmpty() &&
                feedChunks == 1
        }
        scheduleFeedAutoRefresh()
        consumePendingTutorial()
    }

    /** Allonge la liste quand le bas approche : le lot suivant est déjà rendu
     *  au moment où l'utilisateur l'atteint, sans bouton ni attente. */
    private fun maybeLoadMoreFeed(scroll: View) {
        if (currentRoute != "home") return
        if (feedChunks * FEED_PAGE_SIZE >= feedFilteredCount) return
        val child = (scroll as ViewGroup).getChildAt(0) ?: return
        val remaining = child.height - scroll.height - scroll.scrollY
        if (remaining > dp(FEED_PRELOAD_DP)) return
        feedChunks++
        feedRenderList?.invoke()
    }

    /** Commande unique qui remplace les trois menus de filtre empilés. */
    private fun filterButton(onOpen: () -> Unit): LinearLayout {
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(14), 0, dp(12), 0)
            minimumHeight = dp(52)
            isClickable = true
            isFocusable = true
            setOnClickListener { onOpen() }
            tactile(0.98f)
        }
        row.addView(iconView(R.drawable.ic_filter, 18, ACCENT_DARK), LinearLayout.LayoutParams(dp(18), dp(18)))
        row.addView(label("Filtrer les matchs", 14f, ACCENT_DARK, bold = true).apply {
            setPadding(dp(9), 0, dp(6), 0)
        }, LinearLayout.LayoutParams(0, -2, 1f))
        val badge = label("", 11f, PANEL, bold = true).apply {
            gravity = Gravity.CENTER
            setPadding(dp(8), dp(2), dp(8), dp(2))
            background = pillBackground(LIME)
            visibility = View.GONE
        }
        row.addView(badge, LinearLayout.LayoutParams(-2, -2))
        row.addView(
            iconView(R.drawable.ic_chevron, 16, MUTED).apply { rotation = 90f },
            LinearLayout.LayoutParams(dp(16), dp(16)).apply { leftMargin = dp(6) }
        )
        feedFilterButton = row
        feedFilterBadge = badge
        updateFilterButton()
        return row
    }

    private fun activeFilterCount(): Int =
        (if (feedSportFilter != null) 1 else 0) +
            (if (feedStatusFilter != 0) 1 else 0) +
            (if (feedLeagueFilter.isNotEmpty()) 1 else 0)

    private fun updateFilterButton() {
        val active = activeFilterCount()
        feedFilterBadge?.apply {
            text = active.toString()
            visibility = if (active > 0) View.VISIBLE else View.GONE
        }
        feedFilterButton?.apply {
            background = softBox(13).apply { if (active > 0) setStroke(dp(1), LIME) }
            contentDescription =
                if (active > 0) "Filtrer les matchs, $active filtre actif" else "Filtrer les matchs"
        }
    }

    private fun filterChip(text: String, selected: Boolean, onClick: () -> Unit): TextView =
        label(text, 13f, if (selected) PANEL else WHITE, bold = selected).apply {
            setPadding(dp(13), dp(8), dp(13), dp(8))
            background = if (selected) pillBackground(LIME) else GradientDrawable().apply {
                setColor(SOFT)
                cornerRadius = dp(30).toFloat()
                setStroke(dp(1), LINE)
            }
            isClickable = true
            isFocusable = true
            contentDescription = if (selected) "$text, sélectionné" else text
            setOnClickListener { onClick() }
            layoutParams = ViewGroup.MarginLayoutParams(-2, -2).apply {
                topMargin = dp(4)
                rightMargin = dp(7)
                bottomMargin = dp(4)
            }
        }

    /** Ligne de ligue : logo de compétition, nom et indicateur de sélection. */
    private fun leagueRow(
        name: String,
        logoUrl: String?,
        selected: Boolean,
        iconRes: Int,
        onClick: () -> Unit
    ): LinearLayout {
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            minimumHeight = dp(46)
            setPadding(dp(8), dp(6), dp(8), dp(6))
            tag = name
            isClickable = true
            isFocusable = true
            contentDescription = name + if (selected) ", sélectionnée" else ""
            background = if (selected) GradientDrawable().apply {
                setColor(SOFT_PURPLE)
                cornerRadius = dp(12).toFloat()
                setStroke(dp(1), LINE)
            } else null
            setOnClickListener { onClick() }
        }
        val logo = if (logoUrl.isNullOrBlank()) iconView(iconRes, 18, MUTED) else logoView(logoUrl, name, 22)
        row.addView(logo, LinearLayout.LayoutParams(dp(22), dp(22)))
        row.addView(label(name, 13f, WHITE, bold = selected).apply {
            setPadding(dp(10), 0, dp(8), 0)
            maxLines = 2
            ellipsize = android.text.TextUtils.TruncateAt.END
        }, LinearLayout.LayoutParams(0, -2, 1f))
        val check = TextView(this).apply {
            text = if (selected) "✓" else ""
            textSize = 13f
            gravity = Gravity.CENTER
            setTextColor(PANEL)
            contentDescription = if (selected) "Sélectionnée" else "Non sélectionnée"
            background = if (selected) roundedFill(LIME, 11) else GradientDrawable().apply {
                shape = GradientDrawable.OVAL
                setColor(Color.TRANSPARENT)
                setStroke(dp(1), LINE)
            }
        }
        row.addView(check, LinearLayout.LayoutParams(dp(22), dp(22)))
        return row
    }

    private fun openFilterSheet(sports: List<String>, leagues: List<String>) {
        var draftSport = feedSportFilter
        var draftStatus = feedStatusFilter
        val draftLeagues = feedLeagueFilter.toMutableSet()
        var query = ""

        fun countFor(): Int {
            var count = 0
            for (i in 0 until currentMatches.length()) {
                val match = currentMatches.optJSONObject(i) ?: continue
                if (draftSport != null && sportOf(match) != draftSport) continue
                if (draftLeagues.isNotEmpty() && leagueOf(match) !in draftLeagues) continue
                val status = matchStatus(match)
                when (draftStatus) {
                    1 -> if (status != "En direct") continue
                    2 -> if (status != "À venir") continue
                    3 -> if (status != "Terminé") continue
                }
                count++
            }
            return count
        }

        val dialog = SheetDialog()
        val sheet = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(18), dp(10), dp(18), dp(14))
            background = GradientDrawable().apply {
                setColor(PANEL)
                val radius = dp(26).toFloat()
                cornerRadii = floatArrayOf(radius, radius, radius, radius, 0f, 0f, 0f, 0f)
            }
        }
        dialog.sheetView = sheet
        sheet.addView(View(this).apply { background = pillBackground(LINE) }, LinearLayout.LayoutParams(dp(44), dp(4)).apply {
            gravity = Gravity.CENTER_HORIZONTAL
            bottomMargin = dp(12)
        })
        val heading = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        heading.addView(label("Filtrer les matchs", 19f, WHITE, bold = true).apply {
            if (Build.VERSION.SDK_INT >= 28) isAccessibilityHeading = true
        }, LinearLayout.LayoutParams(0, -2, 1f))
        heading.addView(label("Fermer", 12f, MUTED, bold = true).apply {
            setPadding(dp(12), dp(8), 0, dp(8))
            isClickable = true
            isFocusable = true
            contentDescription = "Fermer les filtres sans appliquer"
            setOnClickListener { dialog.dismiss() }
        }, LinearLayout.LayoutParams(-2, -2))
        sheet.addView(heading)
        sheet.addView(label("Sports, statuts et ligues", 12f, MUTED).withMargin(top = 3, bottom = 10))

        val applyButton = actionButton("Afficher les matchs") {
            feedSportFilter = draftSport
            feedStatusFilter = draftStatus
            feedLeagueFilter = draftLeagues.toSet()
            feedChunks = 1
            updateFilterButton()
            feedScroll?.scrollTo(0, 0)
            feedRenderList?.invoke()
            dialog.dismiss()
        }
        fun updateApply() {
            val count = countFor()
            applyButton.text = if (count == 0) "Aucun match" else "Afficher les matchs ($count)"
            applyButton.alpha = if (count == 0) 0.65f else 1f
        }

        fun sectionLabel(text: String): TextView = label(text, 11f, MUTED, bold = true).apply {
            letterSpacing = 0.09f
            setPadding(0, dp(10), 0, dp(4))
        }

        // Sports
        val sportChips = FlowRow(this)
        fun rebuildSports() {
            sportChips.removeAllViews()
            (listOf<String?>(null) + sports).forEach { sport ->
                val selected = draftSport == sport
                sportChips.addView(filterChip(sport ?: "Tous les sports", selected) {
                    draftSport = sport
                    rebuildSports()
                    updateApply()
                })
            }
        }

        // Statuts
        val statusChips = FlowRow(this)
        fun rebuildStatuses() {
            statusChips.removeAllViews()
            FEED_STATUSES.forEachIndexed { index, status ->
                statusChips.addView(filterChip(status, draftStatus == index) {
                    draftStatus = index
                    rebuildStatuses()
                    updateApply()
                })
            }
        }

        // Ligues : recherche, « toutes » puis une ligne par compétition du flux.
        val search = EditText(this).apply {
            hint = "Rechercher une ligue"
            textSize = 13f
            setTextColor(WHITE)
            setHintTextColor(INPUT_HINT)
            maxLines = 1
            background = softBox(12)
            setPadding(dp(12), dp(9), dp(12), dp(9))
            imeOptions = android.view.inputmethod.EditorInfo.IME_ACTION_DONE
            contentDescription = "Rechercher une ligue"
            setOnEditorActionListener { _, _, _ ->
                (getSystemService(android.content.Context.INPUT_METHOD_SERVICE) as android.view.inputmethod.InputMethodManager)
                    .hideSoftInputFromWindow(windowToken, 0)
                true
            }
        }
        val leagueRows = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        fun rebuildLeagues() {
            leagueRows.removeAllViews()
            val all = draftLeagues.isEmpty()
            leagueRows.addView(leagueRow("Toutes les ligues", null, all, R.drawable.ic_layers) {
                draftLeagues.clear()
                rebuildLeagues()
                updateApply()
            }.apply { tag = null }, fullWidth())
            leagues.forEach { league ->
                val selected = league in draftLeagues
                val row = leagueRow(league, feedLeagueLogos[league], selected, R.drawable.ic_trophy) {
                    if (selected) draftLeagues.remove(league) else draftLeagues.add(league)
                    rebuildLeagues()
                    updateApply()
                }
                row.visibility = if (query.isBlank() || league.contains(query, ignoreCase = true)) View.VISIBLE else View.GONE
                leagueRows.addView(row, fullWidth())
            }
        }
        search.addTextChangedListener(object : android.text.TextWatcher {
            override fun afterTextChanged(s: android.text.Editable?) {
                query = s?.toString()?.trim().orEmpty()
                for (i in 0 until leagueRows.childCount) {
                    val row = leagueRows.getChildAt(i)
                    val name = row.tag as? String
                    // « Toutes les ligues » reste visible : c'est le retour au flux complet.
                    row.visibility = if (name == null || query.isBlank() || name.contains(query, ignoreCase = true)) {
                        View.VISIBLE
                    } else {
                        View.GONE
                    }
                }
            }
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) = Unit
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) = Unit
        })

        // Seule la liste des ligues défile : les sections et la recherche
        // restent visibles pendant la saisie.
        sheet.addView(sectionLabel("SPORT"))
        sheet.addView(sportChips, fullWidth())
        sheet.addView(sectionLabel("STATUT"))
        sheet.addView(statusChips, fullWidth())
        sheet.addView(sectionLabel("LIGUES"))
        sheet.addView(search, fullWidth().also { it.bottomMargin = dp(6) })

        val leagueScroll = ScrollView(this).apply {
            clipToPadding = false
            addView(leagueRows, LinearLayout.LayoutParams(-1, -2))
        }
        sheet.addView(leagueScroll, LinearLayout.LayoutParams(-1, 0, 1f).apply { topMargin = dp(2) })

        val footer = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        footer.addView(secondaryButton("Réinitialiser") {
            draftSport = null
            draftStatus = 0
            draftLeagues.clear()
            rebuildSports()
            rebuildStatuses()
            rebuildLeagues()
            updateApply()
        }, LinearLayout.LayoutParams(0, dp(50), 1f))
        footer.addView(applyButton, LinearLayout.LayoutParams(0, dp(50), 1.8f).apply { leftMargin = dp(8) })
        sheet.addView(footer, fullWidth().also { it.topMargin = dp(12) })

        dialog.setContentView(sheet)
        rebuildSports()
        rebuildStatuses()
        rebuildLeagues()
        updateApply()
        dialog.show()
    }

    /** Bottom sheet animée : glissement depuis le bas à l'ouverture comme à la
     *  fermeture, coins supérieurs arrondis, fond transparent. */
    private inner class SheetDialog : Dialog(this, R.style.Theme_ORACXPRED_BottomSheet) {
        var sheetView: View? = null
        private var closing = false

        override fun show() {
            super.show()
            // Panneau volontairement haut : la liste des ligues profite de
            // l'espace restant, les petites tailles d'écran la font défiler.
            val height = (resources.displayMetrics.heightPixels * 0.92f).toInt()
            window?.apply {
                setBackgroundDrawable(ColorDrawable(Color.TRANSPARENT))
                setLayout(ViewGroup.LayoutParams.MATCH_PARENT, height)
                setGravity(Gravity.BOTTOM)
                addFlags(WindowManager.LayoutParams.FLAG_DIM_BEHIND)
                setDimAmount(0.45f)
                // Le clavier ne doit pas masquer « Afficher les matchs ».
                setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE)
            }
            val view = sheetView ?: return
            view.post {
                view.translationY = view.height.toFloat()
                view.animate().translationY(0f).setDuration(230)
                    .setInterpolator(android.view.animation.DecelerateInterpolator()).start()
            }
        }

        override fun dismiss() {
            val view = sheetView
            if (view == null || closing || !isShowing) {
                finishDismiss()
                return
            }
            closing = true
            view.animate().translationY(view.height.toFloat()).setDuration(170)
                .withEndAction { finishDismiss() }.start()
            // Filet de sécurité si la vue est détachée avant la fin de l'animation.
            view.postDelayed({ finishDismiss() }, 260)
        }

        fun finishDismiss() {
            closing = false
            runCatching { super.dismiss() }
        }
    }

    private fun matchCard(match: JSONObject): View {
        // La carte garde exactement son dessin ; seuls le filet de gauche et la
        // pastille RÉEL / VIRTUEL rappellent le monde dont vient le match.
        val realWorld = match.optBoolean("REAL")
        val pesWorld = match.optBoolean("PES")
        val segaWorld = match.optBoolean("SEGA")
        val card = cardColumn().apply {
            background = worldCardBackground(
                when {
                    segaWorld -> SEGA_ACCENT
                    realWorld -> REAL_ACCENT
                    pesWorld -> PES_ACCENT
                    else -> VIRTUAL_ACCENT
                })
        }
        val league = leagueOf(match)
        val home = match.optString("O1", "Domicile")
        val away = match.optString("O2", "Extérieur")
        val status = matchStatus(match)

        // En-tête : ligue, sport et pastille de statut, comme les cartes du site.
        val leagueRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        leagueRow.addView(logoView(feedLogoUrl(match, "CHIMG", "LI", "logo_leagues"), league, 20), LinearLayout.LayoutParams(dp(20), dp(20)))
        sportLogoUrl(match).takeIf(String::isNotBlank)?.let { leagueRow.addView(logoView(it, sportOf(match), 18), LinearLayout.LayoutParams(dp(18), dp(18)).apply { leftMargin = dp(5) }) }
        leagueRow.addView(label("${league.uppercase(java.util.Locale.FRENCH)} · ${sportOf(match)}", 10f, MUTED, bold = true).apply {
            setPadding(dp(6), 0, 0, 0)
            maxLines = 1
            ellipsize = android.text.TextUtils.TruncateAt.END
        }, LinearLayout.LayoutParams(0, -2, 1f))
        leagueRow.addView(worldPill(realWorld, pesWorld, segaWorld), LinearLayout.LayoutParams(-2, -2).apply { leftMargin = dp(6) })
        leagueRow.addView(statusPill(status), LinearLayout.LayoutParams(-2, -2).apply { leftMargin = dp(6) })
        card.addView(leagueRow)
        card.addView(label(kickoff(match.optLong("S", 0)), 10f, MUTED).withMargin(top = 3))

        // Ligne de score : logos ronds, noms d’équipes et score central.
        // Avec une police très agrandie, deux équipes côte à côte ne laissent
        // pas assez de place aux noms : on passe sur deux lignes lisibles.
        val largeTeams = resources.configuration.fontScale > 1.3f
        val scoreline = LinearLayout(this).apply {
            orientation = if (largeTeams) LinearLayout.VERTICAL else LinearLayout.HORIZONTAL
            gravity = if (largeTeams) Gravity.CENTER_HORIZONTAL else Gravity.CENTER_VERTICAL
        }
        val scoreText = feedScoreText(match, status)
        val scoreView = label(scoreText, 15f, ACCENT_DARK, bold = true).apply {
            gravity = Gravity.CENTER
            setPadding(dp(10), dp(7), dp(10), dp(7))
            background = roundedFill(SOFT_PURPLE, 10)
        }
        if (largeTeams) {
            scoreline.addView(teamBlock(home, feedLogoUrl(match, "O1IMG", "O1I", "logo_teams"), awaySide = false), fullWidth())
            scoreline.addView(scoreView, LinearLayout.LayoutParams(-2, -2).apply {
                gravity = Gravity.CENTER_HORIZONTAL
                topMargin = dp(7)
                bottomMargin = dp(7)
            })
            scoreline.addView(teamBlock(away, feedLogoUrl(match, "O2IMG", "O2I", "logo_teams"), awaySide = false), fullWidth())
        } else {
            scoreline.addView(teamBlock(home, feedLogoUrl(match, "O1IMG", "O1I", "logo_teams"), awaySide = false), LinearLayout.LayoutParams(0, -2, 1f))
            scoreline.addView(scoreView, LinearLayout.LayoutParams(-2, -2).apply { leftMargin = dp(6); rightMargin = dp(6) })
            scoreline.addView(teamBlock(away, feedLogoUrl(match, "O2IMG", "O2I", "logo_teams"), awaySide = true), LinearLayout.LayoutParams(0, -2, 1f))
        }
        card.addView(scoreline, fullWidth().also { it.topMargin = dp(11); it.bottomMargin = dp(11) })

        // Cotes 1X2 dans des puces claires.
        val odds = oddsMap(match)
        if (odds.isNotEmpty()) {
            val oddsRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
            listOf(1 to "1", 2 to "X", 3 to "2").forEachIndexed { index, entry ->
                val chip = label("${entry.second}   ${odds[entry.first] ?: "—"}", 11f, ACCENT_DARK, bold = true).apply {
                    gravity = Gravity.CENTER
                    setPadding(dp(6), dp(8), dp(6), dp(8))
                    background = softBox(9)
                }
                oddsRow.addView(chip, LinearLayout.LayoutParams(0, -2, 1f).apply { if (index > 0) leftMargin = dp(6) })
            }
            card.addView(oddsRow, fullWidth())
        }

        if (segaWorld) {
            val markets = match.optJSONArray("SEGAMARKETS") ?: JSONArray()
            var totalOutcomes = 0
            for (mi in 0 until markets.length()) {
                totalOutcomes += markets.optJSONObject(mi)?.optJSONArray("outcomes")?.length() ?: 0
            }
            if (totalOutcomes > 0) {
                val marketsBox = LinearLayout(this).apply {
                    orientation = LinearLayout.VERTICAL
                    visibility = View.GONE
                }
                for (mi in 0 until markets.length()) {
                    val market = markets.optJSONObject(mi) ?: continue
                    val outcomes = market.optJSONArray("outcomes") ?: continue
                    if (outcomes.length() == 0) continue
                    marketsBox.addView(label(market.optString("name").uppercase(java.util.Locale.FRENCH), 9f, MUTED, bold = true)
                        .withMargin(top = 8, bottom = 2))
                    for (oi in 0 until outcomes.length()) {
                        val outcome = outcomes.optJSONObject(oi) ?: continue
                        val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
                        row.addView(label(outcome.optString("label"), 12f, WHITE), LinearLayout.LayoutParams(0, -2, 1f))
                        row.addView(label(if (outcome.optBoolean("blocked", false)) "—" else outcome.optString("odd"), 12f, SEGA_ACCENT, bold = true))
                        marketsBox.addView(row, fullWidth().also { it.topMargin = dp(3) })
                    }
                }
                val toggle = label("$totalOutcomes paris disponibles ▼", 11f, SEGA_ACCENT, bold = true).apply {
                    setPadding(0, dp(9), 0, 0)
                    isClickable = true
                    setOnClickListener {
                        val show = marketsBox.visibility != View.VISIBLE
                        marketsBox.visibility = if (show) View.VISIBLE else View.GONE
                        text = "$totalOutcomes paris disponibles ${if (show) "▲" else "▼"}"
                    }
                }
                card.addView(toggle, fullWidth())
                card.addView(marketsBox, fullWidth())
            }
            val cardActions = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
            cardActions.addView(actionButton("Pronostic IA →") { showSegaMatchDetail(match, includePrediction = true) },
                LinearLayout.LayoutParams(0, dp(48), 1f))
            cardActions.addView(secondaryButton("Détails") { showSegaMatchDetail(match, includePrediction = false) },
                LinearLayout.LayoutParams(0, dp(48), 1f).apply { leftMargin = dp(8) })
            card.addView(cardActions, fullWidth().also { it.topMargin = dp(11) })
        } else if (pesWorld) {
            val cardActions = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
            cardActions.addView(actionButton("Analyser ce match") { showPesMatchDetail(match, includePrediction = true) },
                LinearLayout.LayoutParams(0, dp(48), 1f))
            cardActions.addView(secondaryButton("Détails") { showPesMatchDetail(match, includePrediction = false) },
                LinearLayout.LayoutParams(0, dp(48), 1f).apply { leftMargin = dp(8) })
            card.addView(cardActions, fullWidth().also { it.topMargin = dp(11) })
        } else if (realWorld) {
            val cardActions = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
            cardActions.addView(actionButton("Analyser ce match") { showRealMatchDetail(match, includePrediction = true) },
                LinearLayout.LayoutParams(0, dp(48), 1f))
            cardActions.addView(secondaryButton("Détails") { showRealMatchDetail(match, includePrediction = false) },
                LinearLayout.LayoutParams(0, dp(48), 1f).apply { leftMargin = dp(8) })
            card.addView(cardActions, fullWidth().also { it.topMargin = dp(11) })
        } else {
            val cardActions = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
            cardActions.addView(actionButton("Analyser ce match") { requestMatchAnalysis(match) },
                LinearLayout.LayoutParams(0, dp(48), 1f))
            cardActions.addView(secondaryButton("Détails") { showMatchDetail(match) },
                LinearLayout.LayoutParams(-2, dp(48)).apply { leftMargin = dp(8) })
            card.addView(cardActions, fullWidth().also { it.topMargin = dp(11) })
        }
        // Toute la carte ouvre une fiche : pronostics pour le FIFA, direct et
        // statistiques pour le monde réel.
        card.isClickable = true
        card.isFocusable = true
        card.contentDescription = "Match $home contre $away, $league, $status, " +
            (if (segaWorld) "SEGA Football. Ouvrir le pronostic IA ou les détails."
            else if (pesWorld) "PES virtuel. Analyser avec Solana PES ou ouvrir le détail."
            else if (realWorld) "football réel. Analyser avec CALIBRE ou ouvrir le direct et les statistiques."
            else "FIFA virtuel. Analyser ou ouvrir le détail.")
        card.setOnClickListener {
            when {
                segaWorld -> showSegaMatchDetail(match, includePrediction = false)
                realWorld -> showRealMatchDetail(match, includePrediction = false)
                pesWorld -> showPesMatchDetail(match, includePrediction = false)
                else -> showMatchDetail(match)
            }
        }
        card.tactile(0.985f)
        return card
    }

    private fun teamBlock(name: String, logoUrl: String, awaySide: Boolean): LinearLayout {
        val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        val logo = logoView(logoUrl, name, 32)
        val text = label(name, 14f, WHITE, bold = true).apply {
            maxLines = 2
            ellipsize = android.text.TextUtils.TruncateAt.END
            gravity = if (awaySide) Gravity.RIGHT else Gravity.LEFT
            setPadding(if (awaySide) 0 else dp(7), 0, if (awaySide) dp(7) else 0, 0)
        }
        if (awaySide) {
            row.addView(text, LinearLayout.LayoutParams(0, -2, 1f))
            row.addView(logo, LinearLayout.LayoutParams(dp(32), dp(32)))
        } else {
            row.addView(logo, LinearLayout.LayoutParams(dp(32), dp(32)))
            row.addView(text, LinearLayout.LayoutParams(0, -2, 1f))
        }
        return row
    }

    private fun statusPill(status: String): TextView {
        val (background, foreground) = when (status) {
            "En direct" -> if (nexusUi) palette.softAccent to GRADIENT_END else LIVE_BG to LIVE_TEXT
            "Terminé" -> palette.neutralPillBg to palette.neutralPillText
            else -> SOFT_PURPLE to palette.accentPillText
        }
        return label(status.uppercase(java.util.Locale.FRENCH), 9f, foreground, bold = true).apply {
            setPadding(dp(8), dp(4), dp(8), dp(4))
            this.background = pillBackground(background)
        }
    }

    /** Pastille du monde, à côté du statut : lime pour le réel, violet pour le virtuel. */
    private fun worldPill(realWorld: Boolean, pesWorld: Boolean = false, segaWorld: Boolean = false): TextView =
        label(if (segaWorld) "SEGA" else if (realWorld) "RÉEL" else if (pesWorld) "PES" else "VIRTUEL", 9f,
            when {
                segaWorld -> SEGA_INK
                realWorld -> REAL_INK
                pesWorld -> PES_INK
                else -> palette.accentPillText
            }, bold = true).apply {
            setPadding(dp(7), dp(4), dp(7), dp(4))
            background = pillBackground(
                when {
                    segaWorld -> SEGA_ACCENT
                    realWorld -> REAL_ACCENT
                    pesWorld -> PES_ACCENT
                    else -> SOFT_PURPLE
                })
        }

    /** Fond de la carte habituel, avec le filet de 4 dp collé au bord gauche. */
    private fun worldCardBackground(accent: Int): Drawable {
        val radius = dp(18).toFloat()
        val bar = dp(4).toFloat()
        val stroke = dp(1).toFloat()
        return object : Drawable() {
            private val paint = Paint(Paint.ANTI_ALIAS_FLAG)
            private val card = RectF()
            private val edge = RectF()
            private val clip = Path()
            override fun draw(canvas: Canvas) {
                card.set(stroke / 2, stroke / 2, bounds.width() - stroke / 2, bounds.height() - stroke / 2)
                paint.style = Paint.Style.FILL
                paint.color = PANEL
                canvas.drawRoundRect(card, radius, radius, paint)
                paint.style = Paint.Style.STROKE
                paint.strokeWidth = stroke
                paint.color = LINE
                canvas.drawRoundRect(card, radius, radius, paint)
                paint.style = Paint.Style.FILL
                paint.color = accent
                clip.reset()
                clip.addRoundRect(RectF(0f, 0f, bounds.width().toFloat(), bounds.height().toFloat()),
                    radius, radius, Path.Direction.CW)
                canvas.save()
                canvas.clipPath(clip)
                edge.set(-radius, 0f, bar, bounds.height().toFloat())
                canvas.drawRoundRect(edge, radius, radius, paint)
                canvas.restore()
            }
            override fun setAlpha(alpha: Int) { paint.alpha = alpha }
            override fun setColorFilter(colorFilter: ColorFilter?) { paint.colorFilter = colorFilter }
            @Suppress("DEPRECATION")
            override fun getOpacity(): Int = PixelFormat.TRANSLUCENT
        }
    }

    private var segaDetailMatch: JSONObject? = null

    private fun showSegaMatchDetail(match: JSONObject, includePrediction: Boolean = true) {
        val id = match.optString("I")
        if (id.isBlank()) return
        segaDetailMatch = match
        noteScreen("sega:$id:${if (includePrediction) "prediction" else "details"}") {
            showSegaMatchDetail(match, includePrediction)
        }
        clearContent()
        showPullHint(0f)
        renderSegaHeader(match)
        if (!includePrediction) {
            renderSegaMarkets(match)
            content.addView(actionButton("Pronostic IA →") { showSegaMatchDetail(match, includePrediction = true) },
                fullWidth().also { it.topMargin = dp(10) })
            content.addView(secondaryButton("Retour") { restorePreviousScreen() },
                fullWidth().also { it.topMargin = dp(8) })
            return
        }
        loadSegaPrediction(match)
    }

    /** Même parcours d'accès que FIFA et PES : confirmation, puis débit. */
    private fun loadSegaPrediction(match: JSONObject) {
        val matchId = match.optString("I")
        request("Vérification de l'accès à l'analyse SEGA…", showImmediately = true, task = {
            api.get("/api/sega/match/${android.net.Uri.encode(matchId)}/access")
        }) { result ->
            val response = result.jsonOrNull()
            if (result.ok && response?.optBoolean("confirmation_required") == true) {
                val trial = response.optBoolean("trial_prediction")
                AlertDialog.Builder(this)
                    .setTitle(if (trial) "🎁 Confirmer la prédiction d’essai" else "Confirmer l’analyse SEGA")
                    .setMessage(response.optString("message") + lastCreditNotice(
                        trial, response.optInt("credits_remaining", -1),
                        response.optInt("credits_to_use", 1)))
                    .setNegativeButton("Annuler", null)
                    .setPositiveButton(if (trial) "Confirmer l’essai" else "Confirmer et utiliser 1 crédit") { _, _ ->
                        request("Analyse SEGA du match…", showImmediately = true, task = {
                            api.post("/api/sega/match/${android.net.Uri.encode(matchId)}/access",
                                JSONObject().put("confirmation_token", response.optString("confirmation_token")))
                        }) { confirmed -> fetchSegaPrediction(match, confirmed.jsonOrNull()) }
                    }.show()
                return@request
            }
            if (!result.ok || response?.optBoolean("success") != true) {
                content.addView(messageCard(result.errorMessage("Analyse SEGA momentanément indisponible.")), fullWidth())
            } else fetchSegaPrediction(match, response)
        }
    }

    private fun fetchSegaPrediction(match: JSONObject, access: JSONObject?) {
        val loading = label("Lecture du pronostic SEGA…", 13f, MUTED).withMargin(top = 12)
        content.addView(loading)
        val generation = contentGeneration
        executor.execute {
            val result = SegaEngine.fetchPrediction(match)
            mainHandler.post {
                if (generation != contentGeneration) return@post
                loading.visibility = View.GONE
                if (result.data != null) renderSegaPrediction(match, result.data, access)
                else content.addView(messageCard(result.error ?: SegaEngine.ORACLE_MATCH_ERROR),
                    fullWidth().also { it.topMargin = dp(8) })
                renderSegaMarkets(match)
                content.addView(secondaryButton("Retour") { restorePreviousScreen() },
                    fullWidth().also { it.topMargin = dp(10) })
            }
        }
    }

    private fun renderSegaHeader(match: JSONObject) {
        val league = leagueOf(match)
        val status = matchStatus(match)
        val home = match.optString("O1", "Domicile")
        val away = match.optString("O2", "Extérieur")
        sectionTitle("Fiche du match", "$league · SEGA Football")
        val hero = cardColumn().apply { background = worldCardBackground(SEGA_ACCENT) }
        val leagueRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        leagueRow.addView(logoView(feedLogoUrl(match, "CHIMG", "LI", "logo_leagues"), league, 20), LinearLayout.LayoutParams(dp(20), dp(20)))
        leagueRow.addView(label(league.uppercase(java.util.Locale.FRENCH), 10f, MUTED, bold = true).apply {
            setPadding(dp(6), 0, 0, 0)
            maxLines = 1
            ellipsize = android.text.TextUtils.TruncateAt.END
        }, LinearLayout.LayoutParams(0, -2, 1f))
        leagueRow.addView(worldPill(false, false, true), LinearLayout.LayoutParams(-2, -2).apply { leftMargin = dp(6) })
        leagueRow.addView(statusPill(status), LinearLayout.LayoutParams(-2, -2).apply { leftMargin = dp(6) })
        hero.addView(leagueRow)
        val timing = listOf(kickoff(match.optLong("S", 0)), match.optString("SEGASTATUS")).filter(String::isNotBlank).joinToString(" · ")
        if (timing.isNotBlank()) hero.addView(label(timing, 10f, MUTED).withMargin(top = 3))
        val scoreline = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        scoreline.addView(teamBlock(home, feedLogoUrl(match, "O1IMG", "O1I", "logo_teams"), awaySide = false), LinearLayout.LayoutParams(0, -2, 1f))
        scoreline.addView(label(feedScoreText(match, status), 15f, WHITE, bold = true).apply {
            gravity = Gravity.CENTER
            setPadding(dp(10), dp(7), dp(10), dp(7))
            background = roundedFill(SEGA_ACCENT, 10)
        }, LinearLayout.LayoutParams(-2, -2).apply { leftMargin = dp(6); rightMargin = dp(6) })
        scoreline.addView(teamBlock(away, feedLogoUrl(match, "O2IMG", "O2I", "logo_teams"), awaySide = true), LinearLayout.LayoutParams(0, -2, 1f))
        hero.addView(scoreline, fullWidth().also { it.topMargin = dp(11); it.bottomMargin = dp(6) })
        val odds = oddsMap(match)
        if (odds.isNotEmpty()) {
            val oddsRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
            listOf(1 to "1", 2 to "X", 3 to "2").forEachIndexed { index, entry ->
                oddsRow.addView(label("${entry.second}   ${odds[entry.first] ?: "—"}", 11f, WHITE, bold = true).apply {
                    gravity = Gravity.CENTER
                    setPadding(dp(6), dp(8), dp(6), dp(8))
                    background = softBox(9)
                }, LinearLayout.LayoutParams(0, -2, 1f).apply { if (index > 0) leftMargin = dp(6) })
            }
            hero.addView(oddsRow, fullWidth().also { it.bottomMargin = dp(4) })
        }
        content.addView(hero, fullWidth().also { it.bottomMargin = dp(4) })
    }

    private fun segaSectionCard(index: String, title: String): LinearLayout {
        val card = cardColumn()
        card.addView(label("$index · ${title.uppercase(java.util.Locale.FRENCH)}", 11f, SEGA_ACCENT, bold = true).apply { letterSpacing = 0.1f })
        content.addView(card, fullWidth().also { it.topMargin = dp(8) })
        return card
    }

    private fun segaMeterRow(card: LinearLayout, name: String, value: Double, odd: Double? = null) {
        val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        row.addView(label(name, 13f, WHITE), LinearLayout.LayoutParams(0, -2, 1f))
        row.addView(label(SegaEngine.pct(value), 13f, WHITE, bold = true).apply { fontFeatureSettings = "tnum" })
        card.addView(row, fullWidth().also { it.topMargin = dp(6) })
        if (odd != null && odd > 0) {
            val edge = Math.round((value * odd - 1.0) * 100).toInt()
            card.addView(label(
                "Cote ${SegaEngine.fixed2(odd)} · Valeur ${if (edge >= 0) "+" else ""}$edge %",
                10f, if (value * odd > 1.0) SEGA_ACCENT else MUTED
            ).withMargin(top = 1))
        }
    }

    private fun renderSegaPrediction(match: JSONObject, data: JSONObject, access: JSONObject? = null) {
        val model = data.optJSONObject("model") ?: return
        val pr = data.optJSONObject("prediction") ?: return
        val home = match.optString("O1", "Domicile")
        val away = match.optString("O2", "Extérieur")
        val odds = oddsMap(match)
        val expected = pr.optJSONObject("expectedGoals")
        val homeXg = expected?.optDouble("home", 0.0) ?: 0.0
        val awayXg = expected?.optDouble("away", 0.0) ?: 0.0
        val topScores = pr.optJSONArray("topScores") ?: JSONArray()
        val topScore = topScores.optJSONObject(0)?.optString("score")?.replace(":", " - ") ?: "—"
        val confidence = pr.optDouble("confidence", 0.0)

        val verdict = cardColumn().apply { background = worldCardBackground(SEGA_ACCENT) }
        verdict.addView(label("VERDICT DU MODÈLE", 10f, SEGA_ACCENT, bold = true).apply { letterSpacing = 0.16f })
        verdict.addView(label(SegaEngine.pickLabel(pr.optString("pick"), home, away), 22f, WHITE, bold = true).withMargin(top = 6))
        verdict.addView(label("Score le plus probable $topScore · Buts attendus ${SegaEngine.fixed2(homeXg)} — ${SegaEngine.fixed2(awayXg)}", 12f, MUTED).withMargin(top = 5))
        verdict.addView(label("Confiance ${SegaEngine.pct(confidence)}", 13f, SEGA_ACCENT, bold = true).withMargin(top = 8))
        content.addView(verdict, fullWidth().also { it.topMargin = dp(10) })

        // 01 Probabilités
        val probs = pr.optJSONObject("probabilities")
        val markets = pr.optJSONObject("markets")
        val card01 = segaSectionCard("01", "Probabilités 1 · X · 2")
        if (probs != null) {
            segaMeterRow(card01, "1 — $home", probs.optDouble("home", 0.0), odds[1]?.toDoubleOrNull())
            segaMeterRow(card01, "X — Nul", probs.optDouble("draw", 0.0), odds[2]?.toDoubleOrNull())
            segaMeterRow(card01, "2 — $away", probs.optDouble("away", 0.0), odds[3]?.toDoubleOrNull())
        }
        markets?.optJSONObject("doubleChance")?.let { dc ->
            card01.addView(label("DOUBLE CHANCE", 9f, MUTED, bold = true).withMargin(top = 12, bottom = 2))
            val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
            listOf("1X" to dc.optDouble("homeOrDraw", 0.0), "12" to dc.optDouble("homeOrAway", 0.0), "X2" to dc.optDouble("drawOrAway", 0.0))
                .forEachIndexed { i, (name, value) ->
                    val cell = LinearLayout(this).apply {
                        orientation = LinearLayout.VERTICAL
                        gravity = Gravity.CENTER
                        setPadding(dp(4), dp(8), dp(4), dp(8))
                        background = softBox(10)
                    }
                    cell.addView(label(name, 9f, MUTED, bold = true))
                    cell.addView(label(SegaEngine.pct(value), 13f, WHITE, bold = true).withMargin(top = 2))
                    row.addView(cell, LinearLayout.LayoutParams(0, -2, 1f).apply { if (i > 0) leftMargin = dp(6) })
                }
            card01.addView(row, fullWidth().also { it.topMargin = dp(4) })
        }

        // 02 Buts
        val card02 = segaSectionCard("02", "Buts")
        val overUnder = pr.optJSONArray("overUnder") ?: JSONArray()
        for (i in 0 until overUnder.length()) {
            val row = overUnder.optJSONObject(i) ?: continue
            val line = row.optDouble("line", 0.0)
            val over = row.optDouble("over", 0.0)
            val under = row.optDouble("under", 1.0 - over)
            val lineRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
            lineRow.addView(label("Total ${SegaEngine.fixed1(line)}", 13f, WHITE, bold = true), LinearLayout.LayoutParams(0, -2, 1f))
            lineRow.addView(label("plus ${SegaEngine.pct(over)} · moins ${SegaEngine.pct(under)}", 11f, MUTED))
            card02.addView(lineRow, fullWidth().also { it.topMargin = dp(6) })
        }
        val btts = pr.optDouble("bothTeamsScore", 0.0)
        segaMeterRow(card02, "Les deux marquent — oui", btts)
        segaMeterRow(card02, "Les deux marquent — non", 1.0 - btts)
        markets?.optJSONObject("parity")?.let { parity ->
            segaMeterRow(card02, "Pair", parity.optDouble("even", 0.0))
            segaMeterRow(card02, "Impair", parity.optDouble("odd", 0.0))
        }

        // 03 Totaux par équipe
        val teamTotals = markets?.optJSONObject("teamTotals")
        val allowedTotals = setOf(0.5, 1.5, 2.5)
        fun totalRows(team: String, arr: JSONArray?): List<Triple<String, Double, JSONObject>> {
            val result = ArrayList<Triple<String, Double, JSONObject>>()
            if (arr == null) return result
            for (i in 0 until arr.length()) {
                val row = arr.optJSONObject(i) ?: continue
                val line = row.optDouble("line", -1.0)
                if (allowedTotals.any { kotlin.math.abs(it - line) < 0.001 }) result.add(Triple(team, line, row))
            }
            return result
        }
        val teamRows = totalRows(home, teamTotals?.optJSONArray("home")) + totalRows(away, teamTotals?.optJSONArray("away"))
        if (teamRows.isNotEmpty()) {
            val card03 = segaSectionCard("03", "Totaux par équipe")
            for ((team, line, row) in teamRows) {
                val lineRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
                lineRow.addView(label("$team · ${SegaEngine.fixed1(line)}", 12f, WHITE), LinearLayout.LayoutParams(0, -2, 1f))
                lineRow.addView(label("plus ${SegaEngine.pct(row.optDouble("over", 0.0))} · moins ${SegaEngine.pct(row.optDouble("under", 0.0))}", 11f, MUTED))
                card03.addView(lineRow, fullWidth().also { it.topMargin = dp(5) })
            }
        }

        // 04 Handicaps
        val handicaps = markets?.optJSONObject("handicaps")
        if (handicaps != null) {
            val card04 = segaSectionCard("04", "Handicaps")
            val homeRows = handicaps.optJSONArray("home")
            val awayRows = handicaps.optJSONArray("away")
            fun findLine(rows: JSONArray?, target: Double): JSONObject? {
                if (rows == null) return null
                for (i in 0 until rows.length()) {
                    val row = rows.optJSONObject(i) ?: continue
                    if (kotlin.math.abs(row.optDouble("line", 9999.0) - target) < 0.001) return row
                }
                return null
            }
            val head = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
            head.addView(label("LIGNE", 9f, MUTED, bold = true), LinearLayout.LayoutParams(0, -2, 1f))
            head.addView(label(home.uppercase(java.util.Locale.FRENCH), 9f, MUTED, bold = true).apply {
                maxLines = 1; ellipsize = android.text.TextUtils.TruncateAt.END
            }, LinearLayout.LayoutParams(0, -2, 1f).also { it.gravity = Gravity.RIGHT })
            head.addView(label(away.uppercase(java.util.Locale.FRENCH), 9f, MUTED, bold = true).apply {
                maxLines = 1; ellipsize = android.text.TextUtils.TruncateAt.END
            }, LinearLayout.LayoutParams(0, -2, 1f).also { it.gravity = Gravity.RIGHT })
            card04.addView(head, fullWidth().also { it.topMargin = dp(4) })
            listOf(-1.5, -0.5, 0.5, 1.5).forEach { line ->
                val hRow = findLine(homeRows, line)
                val aRow = findLine(awayRows, line)
                val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
                row.addView(label(if (line > 0) "+${SegaEngine.oddText(line)}" else SegaEngine.oddText(line), 12f, WHITE, bold = true), LinearLayout.LayoutParams(0, -2, 1f))
                row.addView(label(hRow?.let { SegaEngine.pct(it.optDouble("win", 0.0)) } ?: "—", 12f, WHITE), LinearLayout.LayoutParams(0, -2, 1f).also { it.gravity = Gravity.RIGHT })
                row.addView(label(aRow?.let { SegaEngine.pct(it.optDouble("win", 0.0)) } ?: "—", 12f, WHITE), LinearLayout.LayoutParams(0, -2, 1f).also { it.gravity = Gravity.RIGHT })
                card04.addView(row, fullWidth().also { it.topMargin = dp(5) })
            }
        }

        // 05 Scores exacts
        val card05 = segaSectionCard("05", "Scores exacts")
        if (topScores.length() > 0) {
            val topRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
            for (i in 0 until minOf(5, topScores.length())) {
                val s = topScores.optJSONObject(i) ?: continue
                val cell = LinearLayout(this).apply {
                    orientation = LinearLayout.VERTICAL
                    gravity = Gravity.CENTER
                    setPadding(dp(2), dp(7), dp(2), dp(7))
                    background = softBox(9)
                }
                cell.addView(label(s.optString("score").replace(":", "-"), 12f, WHITE, bold = true))
                cell.addView(label(SegaEngine.pct(s.optDouble("p", 0.0)), 10f, MUTED))
                topRow.addView(cell, LinearLayout.LayoutParams(0, -2, 1f).apply { if (i > 0) leftMargin = dp(4) })
            }
            card05.addView(topRow, fullWidth().also { it.topMargin = dp(6) })
        }
        val dist = pr.optJSONArray("scoreDistribution")
        if (dist != null && dist.length() > 0) {
            card05.addView(label("MATRICE DOMICILE · EXTÉRIEUR", 9f, MUTED, bold = true).withMargin(top = 12, bottom = 4))
            val grid = Array(6) { Array(6) { 0.0 } }
            var maxP = 0.0
            for (i in 0 until dist.length()) {
                val cell = dist.optJSONObject(i) ?: continue
                val h = cell.optInt("home", -1)
                val a = cell.optInt("away", -1)
                if (h in 0..5 && a in 0..5) {
                    val p = cell.optDouble("p", 0.0)
                    grid[h][a] = p
                    if (p > maxP) maxP = p
                }
            }
            for (h in 0..5) {
                val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
                row.addView(label("$h", 10f, MUTED, bold = true), LinearLayout.LayoutParams(dp(16), -2))
                for (a in 0..5) {
                    val p = grid[h][a]
                    val alpha = if (maxP <= 0.0) 0.0 else 0.06 + 0.5 * (p / maxP)
                    val cell = label(SegaEngine.pctInt(p).toString(), 9f, if (alpha > 0.3) WHITE else MUTED, bold = alpha > 0.3).apply {
                        gravity = Gravity.CENTER
                        setPadding(dp(1), dp(4), dp(1), dp(4))
                        background = roundedFill(Color.argb((alpha * 255).toInt(), 0, 125, 243), 6)
                    }
                    row.addView(cell, LinearLayout.LayoutParams(0, -2, 1f).apply { if (a > 0) leftMargin = dp(2) })
                }
                card05.addView(row, fullWidth().also { it.topMargin = dp(3) })
            }
        }

        // 06 Mi-temps
        val firstHalf = SegaEngine.firstHalfScores(pr, 2)
        if (firstHalf.isNotEmpty()) {
            val card06 = segaSectionCard("06", "Mi-temps scores exacts")
            for ((score, p) in firstHalf) {
                val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
                row.addView(label(score.replace(":", " - "), 14f, WHITE, bold = true), LinearLayout.LayoutParams(0, -2, 1f))
                row.addView(label(SegaEngine.pct(p), 12f, MUTED))
                card06.addView(row, fullWidth().also { it.topMargin = dp(5) })
            }
            card06.addView(label("Estimation à partir des buts attendus et de la forme récente (45 % du match).", 10f, MUTED).withMargin(top = 6))
        }

        // 07 Forme & confrontations
        val form = pr.optJSONObject("form")
        val h2h = pr.optJSONObject("h2h")
        if (form != null || h2h != null) {
            val card07 = segaSectionCard("07", "Forme & confrontations")
            fun formText(raw: String?): String = raw.orEmpty().map {
                when (it) { 'W' -> "V"; 'L' -> "D"; 'D' -> "N"; else -> it.toString() }
            }.joinToString(" ")
            if (form != null) {
                val homeForm = form.optString("home")
                val awayForm = form.optString("away")
                if (homeForm.isNotBlank()) card07.addView(label("$home · ${formText(homeForm).ifBlank { "—" }}", 12f, WHITE).withMargin(top = 5))
                if (awayForm.isNotBlank()) card07.addView(label("$away · ${formText(awayForm).ifBlank { "—" }}", 12f, WHITE).withMargin(top = 5))
            }
            if (h2h != null) {
                card07.addView(label(
                    "Confrontations · ${h2h.optInt("played", 0)} joués · ${h2h.optInt("homeWins", 0)} victoires $home · ${h2h.optInt("draws", 0)} nuls · ${h2h.optInt("awayWins", 0)} victoires $away",
                    11f, MUTED).withMargin(top = 8))
            }
        }

        // 08 Le modèle
        val card08 = segaSectionCard("08", "Le modèle")
        card08.addView(label(
            listOf(
                model.optString("league"),
                "${model.optLong("matches", 0)} matchs",
                "${model.optString("from")} → ${model.optString("to")}",
                "moy. ${SegaEngine.fixed2(model.optDouble("avgGoals", 0.0))} buts"
            ).filter(String::isNotBlank).joinToString(" · "),
            12f, WHITE).withMargin(top = 5))
        val backtest = model.optJSONObject("backtest")
        if (backtest != null) {
            card08.addView(label(
                "Backtest · ${backtest.optInt("tested", 0)} testés · précision ${SegaEngine.pct(backtest.optDouble("accuracy", 0.0))} · logloss ${SegaEngine.fixed3(backtest.optDouble("logloss", 0.0))} · référence ${SegaEngine.fixed3(backtest.optDouble("baseline", 0.0))}",
                11f, MUTED).withMargin(top = 5))
        }
        val coverage = model.optJSONObject("marketCoverage")
        if (coverage != null) {
            val supported = coverage.optJSONArray("supported")?.let { arr -> (0 until arr.length()).joinToString(", ") { arr.optString(it) } }.orEmpty()
            val notSupported = coverage.optJSONArray("notSupported")?.let { arr -> (0 until arr.length()).joinToString(", ") { arr.optString(it) } }.orEmpty()
            if (supported.isNotBlank()) card08.addView(label("Marchés couverts · $supported", 10f, MUTED).withMargin(top = 5))
            if (notSupported.isNotBlank()) card08.addView(label("Non couverts · $notSupported", 10f, MUTED).withMargin(top = 3))
        }
        card08.addView(label("Modèle SEGA · probabilités indicatives, sans garantie de résultat.", 10f, MUTED).withMargin(top = 6))

        // Même transparence de débit que FIFA et PES.
        access?.let { paid ->
            val note = when {
                paid.optBoolean("credit_charged") -> "1 crédit de prédiction utilisé · solde restant : ${paid.optInt("credits_remaining", 0)}"
                paid.optBoolean("trial_prediction") -> "Prédiction d’essai utilisée · aucun crédit débité"
                paid.optString("free_reason") == "admin" -> "Compte administrateur · analyse sans débit"
                paid.optString("free_reason") == "already_unlocked" -> "Prédiction déjà débloquée pour ce match · aucun nouveau crédit"
                else -> "Analyse SEGA autorisée"
            }
            content.addView(label(note, 11f, SEGA_ACCENT, bold = true).withMargin(top = 8, bottom = 3))
            if (paid.optBoolean("credit_charged") && !isAdminAccount) {
                refreshCreditBadge(paid.optInt("credits_remaining", 0))
            }
        }

        // Le ticket du match est identique aux prédictions FIFA/PES : il crée
        // directement un code 1xPlatform pour le choix 1X2 du modèle.
        val pickKey = pr.optString("pick")
        val selected = when (pickKey) { "1" -> home; "2" -> away; else -> "Nul" }
        val side = when (pickKey) { "1" -> "HOME"; "2" -> "AWAY"; else -> "DRAW" }
        val codeOdds = oddsMap(match)
        val odd = codeOdds[when (pickKey) { "1" -> 1; "2" -> 3; else -> 2 }]?.replace(',', '.')?.toDoubleOrNull()
        val gameId = match.optLong("SEGAID", 0L)
        if (gameId > 0 && odd != null && odd > 1.0) {
            addMatchCodeTicket(content, home, away, "1X2", selected) { choice ->
                api.post("/api/match/${android.net.Uri.encode(match.optString("I"))}/bookmaker-code",
                    JSONObject().put("bookmaker", choice).put("home", home).put("away", away)
                        .put("market", "1X2").put("selection", selected).put("side", side)
                        .put("book_odds", odd).put("is_sega", true).put("game_id", gameId))
            }
        }
    }

    private fun renderSegaMarkets(match: JSONObject) {
        val markets = match.optJSONArray("SEGAMARKETS") ?: return
        if (markets.length() == 0) return
        content.addView(realSectionTitle("Cotes du flux"))
        for (mi in 0 until markets.length()) {
            val market = markets.optJSONObject(mi) ?: continue
            val outcomes = market.optJSONArray("outcomes") ?: continue
            if (outcomes.length() == 0) continue
            val card = cardColumn()
            card.addView(label(market.optString("name"), 12f, WHITE, bold = true))
            for (oi in 0 until outcomes.length()) {
                val outcome = outcomes.optJSONObject(oi) ?: continue
                val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
                row.addView(label(outcome.optString("label"), 11f, MUTED), LinearLayout.LayoutParams(0, -2, 1f))
                row.addView(label("cote ${if (outcome.optBoolean("blocked", false)) "—" else outcome.optString("odd")}", 11f, WHITE, bold = true))
                card.addView(row, fullWidth().also { it.topMargin = dp(5) })
            }
            content.addView(card, fullWidth().also { it.bottomMargin = dp(6) })
        }
    }

    private fun feedLogoUrl(match: JSONObject, fileKey: String, idKey: String?, folder: String): String {
        val raw = when (val value = match.opt(fileKey)) {
            is JSONArray -> value.optString(0)
            is JSONObject -> value.optString("File", value.optString("Name", value.optString("F")))
            else -> value?.toString().orEmpty()
        }
        val direct = raw.takeIf { it.startsWith("https://", true) || it.startsWith("http://", true) }
            ?.let { runCatching { URL(it).host.lowercase(java.util.Locale.ROOT) to it }.getOrNull() }
        if (direct != null && direct.first in setOf("fifaretrone.onrender.com", "888starz.bet", "www.888starz.bet", "logo-shield-buddy.lovable.app", "v3.traincdn.com")) return direct.second
        var file = raw.replace('\\', '/').substringAfterLast('/').takeIf { it.matches(Regex("[A-Za-z0-9][A-Za-z0-9._-]{0,127}")) }
        if (file.isNullOrBlank() && idKey != null) {
            val id = match.optString(idKey).takeIf { it.matches(Regex("[1-9][0-9]{0,11}")) }
            if (id != null) file = "$id.png"
        }
        if (file == null) return ""
        if (folder == "logo_leagues") {
            val id = match.optString("LI").takeIf { it.matches(Regex("[1-9][0-9]{0,11}")) }.orEmpty()
            val name = match.optString("LE", match.optString("L"))
            return "https://logo-shield-buddy.lovable.app/api/logo/championship?id=${Uri.encode(id)}&img=${Uri.encode(file)}&name=${Uri.encode(name)}"
        }
        if (folder == "logo_teams") {
            // Le site utilise ce relais pour les logos d’équipes ; le proxy 888Starz
            // peut renvoyer une erreur 502 sans que cela bloque l’affichage.
            val id = idKey?.let { match.optString(it) }.orEmpty()
            val nameKey = idKey?.removeSuffix("I").orEmpty()
            val name = match.optString(nameKey + "E").ifBlank { match.optString(nameKey) }
            return "https://logo-shield-buddy.lovable.app/api/logo/team?id=${Uri.encode(id)}&img=${Uri.encode(file)}&name=${Uri.encode(name)}&size=small"
        }
        return "$SERVER_ORIGIN/api/888starz-logo/sfiles/$folder/${Uri.encode(file)}"
    }

    private fun sportLogoUrl(match: JSONObject): String {
        val asset = match.optString("SIMG").replace('\\', '/')
        if (!asset.startsWith("/genfiles/cms/")) return ""
        val filename = asset.removePrefix("/genfiles/cms/")
        if (!filename.matches(Regex("[A-Za-z0-9][A-Za-z0-9._-]{0,127}"))) return ""
        return "$SERVER_ORIGIN/api/888starz-logo/genfiles/cms/${Uri.encode(filename)}"
    }

    private fun logoView(url: String, description: String, sizeDp: Int): ImageView {
        val image = ImageView(this).apply {
            contentDescription = "$description logo"
            scaleType = ImageView.ScaleType.FIT_CENTER
            setPadding(dp(2), dp(2), dp(2), dp(2))
            background = GradientDrawable().apply {
                shape = GradientDrawable.OVAL
                setColor(SOFT_PURPLE)
                setStroke(dp(1), LINE)
            }
            tag = url
        }
        if (url.isNotBlank()) loadLogo(url, image)
        return image
    }

    private fun loadLogo(url: String, target: ImageView, fallback: String = "") {
        target.tag = url
        logoCache.get(url)?.let { target.setImageBitmap(it); return }
        if (url in logoFailed) return
        val disk = logoDiskFile(url)
        if (disk.isFile) BitmapFactory.decodeFile(disk.absolutePath)?.let {
            logoCache.put(url, it)
            target.setImageBitmap(it)
            return
        }
        if (!logoPending.add(url)) {
            mainHandler.postDelayed({
                val cached = logoCache.get(url)
                if (cached != null && target.tag == url) target.setImageBitmap(cached)
                else if (logoPending.contains(url) && target.tag == url) loadLogo(url, target, fallback)
            }, 180)
            return
        }
        logoExecutor.execute {
            try {
                val bitmap = downloadLogo(url) ?: fallback.takeIf(String::isNotBlank)?.let(::downloadLogo)
                if (bitmap != null) {
                    logoFailed.remove(url)
                    logoCache.put(url, bitmap)
                    runCatching { disk.parentFile?.mkdirs(); FileOutputStream(disk).use { output -> bitmap.compress(android.graphics.Bitmap.CompressFormat.PNG, 92, output) } }
                    mainHandler.post { if (target.tag == url) target.setImageBitmap(bitmap) }
                } else logoFailed.add(url)
            } finally {
                logoPending.remove(url)
            }
        }
    }

    private fun preloadVisibleLogos(matches: JSONArray) {
        val urls = LinkedHashSet<String>()
        for (i in 0 until minOf(matches.length(), 20)) {
            val match = matches.optJSONObject(i) ?: continue
            urls.add(feedLogoUrl(match, "O1IMG", "O1I", "logo_teams"))
            urls.add(feedLogoUrl(match, "O2IMG", "O2I", "logo_teams"))
            urls.add(feedLogoUrl(match, "CHIMG", "LI", "logo_leagues"))
        }
        urls.filter(String::isNotBlank).forEach { url ->
            if (logoCache.get(url) == null && url !in logoFailed && !logoDiskFile(url).exists() && logoPending.add(url)) logoExecutor.execute {
                try { downloadLogo(url)?.let { bitmap -> logoCache.put(url, bitmap); val disk = logoDiskFile(url); disk.parentFile?.mkdirs(); FileOutputStream(disk).use { bitmap.compress(android.graphics.Bitmap.CompressFormat.PNG, 92, it) } } } finally { logoPending.remove(url) }
            }
        }
    }

    private fun logoDiskFile(url: String): File = File(File(cacheDir, "oracxpred-logos"), "${url.hashCode().toUInt()}.png")

    private fun downloadLogo(value: String): android.graphics.Bitmap? = runCatching<Bitmap?> {
        val target = if (value.startsWith("/")) URL(SERVER_ORIGIN.trimEnd('/') + value) else URL(value)
        val host = target.host.lowercase(java.util.Locale.ROOT)
        require(host == "fifaretrone.onrender.com" || host == "logo-shield-buddy.lovable.app" || host == "888starz.bet" || host == "www.888starz.bet" || host == "v3.traincdn.com")
        val connection = (target.openConnection() as HttpURLConnection).apply { connectTimeout = 1500; readTimeout = 2500; instanceFollowRedirects = true; setRequestProperty("User-Agent", "ORACXPRED-Android/1.3"); setRequestProperty("Accept", "image/*") }
        try {
            if (connection.responseCode !in 200..299) return@runCatching null
            val bytes = connection.inputStream.use { it.readBytes() }
            val mime = connection.contentType.orEmpty().lowercase(java.util.Locale.ROOT)
            if (mime.contains("svg") || bytes.take(256).toByteArray().toString(Charsets.UTF_8).contains("<svg", ignoreCase = true)) {
                val svg = com.caverock.androidsvg.SVG.getFromInputStream(ByteArrayInputStream(bytes))
                val picture = svg.renderToPicture(192, 192)
                Bitmap.createBitmap(192, 192, Bitmap.Config.ARGB_8888).also { Canvas(it).drawPicture(picture) }
            } else BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
        } finally { connection.disconnect() }
    }.getOrNull()

    /** Fiche du match réel et prédictions CALIBRE quand l'identité est vérifiée. */
    private fun showRealMatchDetail(match: JSONObject, includePrediction: Boolean = true) {
        val id = match.optString("I")
        if (id.isBlank()) return
        noteScreen("real:$id:${if (includePrediction) "prediction" else "details"}") { showRealMatchDetail(match, includePrediction) }
        request(if (includePrediction) "Démarrage de l’analyse CALIBRE…" else "Chargement du direct…",
            showImmediately = includePrediction, task = { api.get("/api/real/match/$id") }) { result ->
            val payload = result.jsonOrNull()?.optJSONObject("Value")
            if (!result.ok || payload == null) {
                clearContent()
                sectionTitle("Détail du match", leagueOf(match))
                content.addView(messageCard(result.errorMessage("Ce match n'est plus dans le flux.")))
                content.addView(secondaryButton("Retour") { restorePreviousScreen() },
                    fullWidth().also { it.topMargin = dp(10) })
                return@request
            }
            renderRealMatch(payload)
            if (includePrediction) loadCalibrePrediction(id)
        }
    }

    private fun renderRealMatch(payload: JSONObject) {
        val match = payload.optJSONObject("match") ?: JSONObject()
        val detail = payload.optJSONObject("detail") ?: JSONObject()
        val league = leagueOf(match)
        val status = matchStatus(match)
        val home = match.optString("O1", "Domicile")
        val away = match.optString("O2", "Extérieur")
        val live = match.optJSONObject("SC")?.optString("CPS", "").orEmpty().isNotBlank()
        clearContent()
        sectionTitle("Détail du match", "$league · football réel")

        // En-tête : compétition, heure, équipes, score courant et chronomètre.
        val hero = cardColumn().apply { background = worldCardBackground(REAL_ACCENT) }
        val leagueRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        leagueRow.addView(logoView(feedLogoUrl(match, "CHIMG", "LI", "logo_leagues"), league, 20), LinearLayout.LayoutParams(dp(20), dp(20)))
        leagueRow.addView(label(league.uppercase(java.util.Locale.FRENCH), 10f, MUTED, bold = true).apply {
            setPadding(dp(6), 0, 0, 0)
            maxLines = 1
            ellipsize = android.text.TextUtils.TruncateAt.END
        }, LinearLayout.LayoutParams(0, -2, 1f))
        leagueRow.addView(worldPill(true), LinearLayout.LayoutParams(-2, -2).apply { leftMargin = dp(6) })
        leagueRow.addView(statusPill(status), LinearLayout.LayoutParams(-2, -2).apply { leftMargin = dp(6) })
        hero.addView(leagueRow)
        hero.addView(label(kickoff(match.optLong("S", 0)), 10f, MUTED).withMargin(top = 3))

        val scoreline = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        scoreline.addView(teamBlock(home, feedLogoUrl(match, "O1IMG", "O1I", "logo_teams"), awaySide = false),
            LinearLayout.LayoutParams(0, -2, 1f))
        scoreline.addView(label(feedScoreText(match, status), 15f, ACCENT_DARK, bold = true).apply {
            gravity = Gravity.CENTER
            setPadding(dp(10), dp(7), dp(10), dp(7))
            background = roundedFill(SOFT_PURPLE, 10)
        }, LinearLayout.LayoutParams(-2, -2).apply { leftMargin = dp(6); rightMargin = dp(6) })
        scoreline.addView(teamBlock(away, feedLogoUrl(match, "O2IMG", "O2I", "logo_teams"), awaySide = true),
            LinearLayout.LayoutParams(0, -2, 1f))
        hero.addView(scoreline, fullWidth().also { it.topMargin = dp(11); it.bottomMargin = dp(6) })

        // Chronomètre : la phase et la minute ne viennent que du direct.
        val phase = detail.optString("phase").trim()
        val minute = if (detail.isNull("minute")) null else detail.optInt("minute")
        val state = listOfNotNull(
            phase.takeIf { live && it.isNotBlank() },
            minute?.let { "$it'" }
        ).joinToString(" · ").ifBlank { if (live) "En cours" else status }
        hero.addView(label(state, 12f, if (live) LIME else MUTED, bold = true).apply { gravity = Gravity.CENTER },
            fullWidth())

        val halves = detail.optJSONArray("halves") ?: JSONArray()
        if (halves.length() > 0) {
            val chips = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
            for (index in 0 until halves.length()) {
                val half = halves.optJSONObject(index) ?: continue
                val chip = label("${half.optString("name")} · ${half.optString("s1")}–${half.optString("s2")}",
                    11f, MUTED, bold = true).apply {
                    gravity = Gravity.CENTER
                    setPadding(dp(6), dp(7), dp(6), dp(7))
                    background = softBox(9)
                }
                chips.addView(chip, LinearLayout.LayoutParams(0, -2, 1f).apply { if (index > 0) leftMargin = dp(6) })
            }
            hero.addView(chips, fullWidth().also { it.topMargin = dp(10) })
        }
        content.addView(hero, fullWidth().also { it.bottomMargin = dp(4) })

        // Statistiques nommées par le flux, avec la part de chaque camp.
        val stats = detail.optJSONArray("stats") ?: JSONArray()
        if (stats.length() > 0) {
            content.addView(realSectionTitle("Statistiques"))
            val card = cardColumn()
            for (index in 0 until stats.length()) {
                val row = stats.optJSONObject(index) ?: continue
                card.addView(realStatRow(row), fullWidth())
            }
            content.addView(card, fullWidth().also { it.bottomMargin = dp(4) })
        }

        // Contexte du terrain, deux informations par ligne.
        val infoCells = mutableListOf<Pair<String, String>>()
        detail.optString("stage").trim().takeIf(String::isNotEmpty)?.let { infoCells += "Journée" to it }
        listOf(detail.optString("stadium"), detail.optString("city"), detail.optString("country"))
            .map(String::trim).filter(String::isNotEmpty).joinToString(" · ")
            .takeIf(String::isNotEmpty)?.let { infoCells += "Stade" to it }
        listOf(detail.optString("weather"), detail.optString("temperature"))
            .map(String::trim).filter(String::isNotEmpty).joinToString(" · ")
            .takeIf(String::isNotEmpty)?.let { infoCells += "Météo" to it }
        detail.optString("wind").trim().takeIf(String::isNotEmpty)?.let { infoCells += "Vent" to it }
        detail.optString("humidity").trim().takeIf(String::isNotEmpty)?.let { infoCells += "Humidité" to "$it %" }
        detail.optString("pressure").trim().takeIf(String::isNotEmpty)?.let { infoCells += "Pression" to "$it mmHg" }
        if (infoCells.isNotEmpty()) {
            content.addView(realSectionTitle("Autour du terrain"))
            val card = cardColumn()
            var index = 0
            while (index < infoCells.size) {
                val line = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
                for (offset in 0..1) {
                    val cell = infoCells.getOrNull(index + offset)
                    if (cell == null) {
                        line.addView(View(this), LinearLayout.LayoutParams(0, -2, 1f).apply { if (offset > 0) leftMargin = dp(8) })
                        continue
                    }
                    val box = LinearLayout(this).apply {
                        orientation = LinearLayout.VERTICAL
                        setPadding(dp(10), dp(8), dp(10), dp(8))
                        background = softBox(10)
                    }
                    box.addView(label(cell.first.uppercase(java.util.Locale.FRENCH), 10f, MUTED, bold = true))
                    box.addView(label(cell.second, 12f, WHITE).withMargin(top = 3))
                    line.addView(box, LinearLayout.LayoutParams(0, -2, 1f).apply { if (offset > 0) leftMargin = dp(8) })
                }
                card.addView(line, fullWidth().also { if (index > 0) it.topMargin = dp(8) })
                index += 2
            }
            content.addView(card, fullWidth().also { it.bottomMargin = dp(4) })
        }

        // Complément FotMob : compositions, xG, statistiques absentes du flux
        // et confrontations. Absent chez les matchs que FotMob ne publie pas.
        payload.optJSONObject("fotmob")?.let { fotmob ->
            renderFotmobComplement(fotmob, home, away, feedHasStats = stats.length() > 0)
        }

        // Marché 1X2 du flux, quand il le publie.
        val odds = oddsMap(match)
        if (odds.isNotEmpty()) {
            content.addView(realSectionTitle("Marché 1X2"))
            val card = cardColumn()
            val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
            listOf(1 to "1", 2 to "X", 3 to "2").forEachIndexed { position, entry ->
                val oddCard = LinearLayout(this).apply {
                    orientation = LinearLayout.VERTICAL
                    gravity = Gravity.CENTER
                    setPadding(dp(8), dp(8), dp(8), dp(8))
                    background = softBox(10)
                }
                oddCard.addView(label(entry.second, 11f, MUTED, bold = true))
                oddCard.addView(label(odds[entry.first] ?: "—", 16f, WHITE, bold = true).withMargin(top = 2))
                row.addView(oddCard, LinearLayout.LayoutParams(0, -2, 1f).apply { if (position > 0) leftMargin = dp(8) })
            }
            card.addView(row, fullWidth())
            content.addView(card, fullWidth().also { it.bottomMargin = dp(4) })
        } else {
            content.addView(label("Cotes 1X2 indisponibles pour ce match.", 12f, MUTED).withMargin(top = dp(14)))
        }

    }

    /**
     * Avertit avant de consommer le dernier crédit : sans recharge, aucune
     * nouvelle analyse payante ne pourra être lancée ensuite.
     */
    private fun lastCreditNotice(trial: Boolean, remaining: Int, credits: Int = 1): String {
        if (trial || remaining < 0 || credits <= 0 || remaining > credits) return ""
        return if (credits == 1)
            "\n\n⚠️ C’est votre dernier crédit : après cette analyse, une recharge sera nécessaire pour en lancer une autre."
        else
            "\n\n⚠️ Cette action consomme vos $credits derniers crédits : une recharge sera nécessaire ensuite."
    }

    private fun loadCalibrePrediction(matchId: String) {
        request("Vérification du match avec CALIBRE…", showImmediately = true, task = {
            api.get("/api/real/match/$matchId/prediction")
        }) { result ->
            val response = result.jsonOrNull()
            if (result.ok && response?.optBoolean("confirmation_required") == true) {
                val trial = response.optBoolean("trial_prediction")
                AlertDialog.Builder(this)
                    .setTitle(if (trial) "🎁 Confirmer la prédiction d’essai" else "Confirmer l’analyse CALIBRE")
                    .setMessage(response.optString("message") + lastCreditNotice(
                        trial,
                        response.optInt("credits_remaining", -1),
                        response.optInt("credits_to_use", 1)))
                    .setNegativeButton("Annuler", null)
                    .setPositiveButton(if (trial) "Confirmer l’essai" else "Confirmer et utiliser 1 crédit") { _, _ ->
                        request("Analyse du match réel avec CALIBRE…", showImmediately = true, task = {
                            api.post("/api/real/match/$matchId/prediction",
                                JSONObject().put("confirmation_token", response.optString("confirmation_token")))
                        }) { confirmed -> renderCalibrePrediction(confirmed) }
                    }
                    .show()
                return@request
            }
            renderCalibrePrediction(result)
        }
    }

    private fun renderCalibrePrediction(result: ApiResult) {
            val response = result.jsonOrNull()
            val prediction = response?.optJSONObject("prediction")
            content.addView(realSectionTitle("Analyse CALIBRE · 9 marchés"))
            if (!result.ok || response?.optBoolean("success") != true || prediction == null) {
                val reason = response?.optString("error")?.takeIf { it.isNotBlank() && it != "null" }
                    ?: result.errorMessage("Prédiction CALIBRE momentanément indisponible.")
                content.addView(messageCard(reason), fullWidth().also { it.bottomMargin = dp(8) })
                return
            }
            val model = prediction.optJSONObject("model") ?: JSONObject()
            val reliability = prediction.optJSONObject("fiabilite") ?: JSONObject()
            val markets = prediction.optJSONObject("marches") ?: JSONObject()
            val summary = cardColumn().apply { background = worldCardBackground(REAL_ACCENT) }
            summary.addView(label(
                "Fiabilité ${reliability.optString("niveau", "—")} · ${reliability.optString("score", "—")}/100",
                13f, WHITE, bold = true))
            summary.addView(label("Modèle ${model.optString("model_version", "—")} · données ${model.optString("data_updated_at", "—")}",
                10f, MUTED).withMargin(top = 5))
            if (response.optBoolean("credit_charged")) {
                val balance = response.optInt("credits_remaining", -1)
                summary.addView(label("1 crédit de prédiction utilisé${if (balance >= 0) " · solde restant : $balance" else ""}",
                    10f, LIME, bold = true).withMargin(top = 5))
                if (balance >= 0 && !isAdminAccount) {
                    NotificationScheduler.handleCreditBalance(this, balance)
                    refreshCreditBadge(balance)
                }
            } else if (response.optBoolean("trial_prediction")) {
                summary.addView(label("Prédiction d’essai utilisée · aucun crédit débité", 10f, LIME, bold = true)
                    .withMargin(top = 5))
            } else {
                // Analyse servie sans nouveau débit : dire pourquoi, au lieu de
                // laisser croire que la prédiction réelle est devenue gratuite.
                val freeNote = when (response.optString("free_reason")) {
                    "admin" -> "Compte administrateur · analyse sans débit"
                    "already_unlocked" -> "Prédiction déjà débloquée pour ce match · aucun nouveau crédit"
                    "trial_used" -> "Prédiction d’essai déjà utilisée pour ce match · aucun crédit débité"
                    else -> null
                }
                if (freeNote != null) summary.addView(label(freeNote, 10f, LIME, bold = true).withMargin(top = 5))
            }
            reliability.optString("explication").takeIf { it.isNotBlank() && it != "null" }?.let { explanation ->
                summary.addView(label(explanation, 10f, MUTED).withMargin(top = 5))
            }
            prediction.optJSONObject("buts_attendus")?.let { goals ->
                summary.addView(label("Buts attendus ${goals.optString("domicile", "—")} – ${goals.optString("exterieur", "—")}",
                    12f, WHITE).withMargin(top = 5))
            }
            content.addView(summary, fullWidth().also { it.bottomMargin = dp(7) })
            val auto = prediction.optJSONObject("auto")?.optJSONObject("selection")
            val primary = auto ?: markets.optJSONObject("1x2")?.optJSONArray("selections")?.let { rows ->
                (0 until rows.length()).mapNotNull { rows.optJSONObject(it) }
                    .maxByOrNull { it.optDouble("probabilite", 0.0) }
            }
            if (primary != null) {
                val marketId = primary.optString("marche", if (auto == null) "1x2" else "")
                val marketName = markets.optJSONObject(marketId)?.optString("nom")
                    ?.takeIf { it.isNotBlank() && it != "null" } ?: marketId.replace('_', ' ')
                val choice = primary.optString("choix", primary.optString("cle", "—"))
                val probability = primary.optDouble("probabilite", Double.NaN)
                val chance = if (probability.isNaN()) "—" else
                    "${String.format(java.util.Locale.US, "%.1f", probability * 100)} %"
                val fair = primary.optDouble("cote_juste", Double.NaN)
                val line = if (primary.isNull("ligne")) "" else " · ligne ${primary.optString("ligne")}"
                val mainPick = cardColumn().apply { background = worldCardBackground(LIME) }
                mainPick.addView(label("PRONOSTIC PRINCIPAL · CALIBRE", 10f, LIME, bold = true))
                mainPick.addView(label(choice, 18f, WHITE, bold = true).withMargin(top = 5))
                mainPick.addView(label("$marketName$line · $chance", 12f, WHITE).withMargin(top = 3))
                if (!fair.isNaN()) mainPick.addView(label(
                    "Cote juste ${"%.2f".format(java.util.Locale.US, fair)}", 10f, MUTED).withMargin(top = 3))
                content.addView(mainPick, fullWidth().also { it.bottomMargin = dp(8) })
            }
            val order = listOf("1x2", "double_chance", "total_buts", "total_equipe_domicile",
                "total_equipe_exterieure", "les_deux_equipes_marquent", "handicap", "pair_impair", "score_exact")
            var count = 0
            order.forEach { key ->
                val market = markets.optJSONObject(key) ?: return@forEach
                val selections = market.optJSONArray("selections") ?: return@forEach
                if (selections.length() == 0) return@forEach
                val card = cardColumn()
                card.addView(label(market.optString("nom", key.replace('_', ' ')), 12f, WHITE, bold = true))
                for (index in 0 until selections.length()) {
                    val selection = selections.optJSONObject(index) ?: continue
                    val probability = selection.optDouble("probabilite", Double.NaN)
                    val chance = if (probability.isNaN()) "—" else "${String.format(java.util.Locale.US, "%.1f", probability * 100)} %"
                    val line = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
                    line.addView(label(selection.optString("choix", selection.optString("cle", "—")), 11f, MUTED),
                        LinearLayout.LayoutParams(0, -2, 1f))
                    line.addView(label(chance, 11f, WHITE, bold = true))
                    val fair = selection.optDouble("cote_juste", Double.NaN)
                    if (!fair.isNaN()) line.addView(label(" · juste ${"%.2f".format(java.util.Locale.US, fair)}", 10f, MUTED))
                    card.addView(line, fullWidth().also { it.topMargin = dp(5) })
                }
                content.addView(card, fullWidth().also { it.bottomMargin = dp(6) })
                count++
            }
            if (count == 0) content.addView(messageCard("CALIBRE n’a publié aucun marché exploitable pour ce match."), fullWidth())
            content.addView(label("Les probabilités sont des estimations, pas une garantie de résultat.", 10f, MUTED)
                .withMargin(top = 3))
    }

    private fun realSectionTitle(text: String): TextView = label(text.uppercase(java.util.Locale.FRENCH), 11f, MUTED, bold = true).apply {
        setPadding(dp(4), dp(18), 0, dp(8))
        letterSpacing = 0.1f
    }

    /** Une statistique : valeur domicile, libellé, valeur extérieure, puis une
     *  barre partagée entre les deux camps quand le flux donne des nombres. */
    private fun realStatRow(row: JSONObject): LinearLayout {
        val block = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(0, dp(7), 0, dp(7)) }
        val home = row.optString("s1").ifBlank { "—" }
        val away = row.optString("s2").ifBlank { "—" }
        val head = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        head.addView(label(home, 13f, WHITE, bold = true), LinearLayout.LayoutParams(dp(44), -2))
        head.addView(label(row.optString("name"), 12f, MUTED, bold = true).apply {
            gravity = Gravity.CENTER
            maxLines = 2
        }, LinearLayout.LayoutParams(0, -2, 1f))
        head.addView(label(away, 13f, WHITE, bold = true).apply { gravity = Gravity.RIGHT }, LinearLayout.LayoutParams(dp(44), -2))
        block.addView(head, fullWidth())
        val left = realNumber(home)
        val right = realNumber(away)
        if (left != null && right != null && left + right > 0) {
            val bar = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                background = roundedFill(SOFT, 3)
            }
            bar.addView(View(this).apply { setBackgroundColor(REAL_ACCENT) },
                LinearLayout.LayoutParams(0, dp(5), (left / (left + right)).toFloat().coerceAtLeast(0.001f)))
            bar.addView(View(this).apply { setBackgroundColor(Color.rgb(154, 166, 189)) },
                LinearLayout.LayoutParams(0, dp(5), (right / (left + right)).toFloat().coerceAtLeast(0.001f)))
            block.addView(bar, fullWidth().also { it.topMargin = dp(5) })
        }
        return block
    }

    private fun realNumber(text: String): Double? =
        text.replace("%", "").trim().replace(',', '.').toDoubleOrNull()

    /* ---------------------------------------------------------------------
     * Match PES : fiche du flux (cotes seules) puis analyse Solana PES
     * payante, avec la même confirmation essai/crédit que CALIBRE.
     * ------------------------------------------------------------------ */

    private var pesDetailMatch: JSONObject? = null

    private fun showPesMatchDetail(match: JSONObject, includePrediction: Boolean = true) {
        val id = match.optString("I")
        if (id.isBlank()) return
        pesDetailMatch = match
        noteScreen("pes:$id:${if (includePrediction) "prediction" else "details"}") {
            showPesMatchDetail(match, includePrediction)
        }
        request(if (includePrediction) "Démarrage de l’analyse Solana PES…" else "Chargement du match PES…",
            showImmediately = includePrediction, task = { api.get("/api/pes/match/$id") }) { result ->
            val payload = result.jsonOrNull()?.optJSONObject("Value")
            if (!result.ok || payload == null) {
                clearContent()
                sectionTitle("Détail du match", leagueOf(match))
                content.addView(messageCard(result.errorMessage("Ce match n'est plus dans le flux PES.")))
                content.addView(secondaryButton("Retour") { restorePreviousScreen() },
                    fullWidth().also { it.topMargin = dp(10) })
                return@request
            }
            renderPesMatch(payload, showAnalyze = !includePrediction)
            if (includePrediction) loadPesPrediction(id)
        }
    }

    private fun renderPesMatch(payload: JSONObject, showAnalyze: Boolean) {
        val match = payload.optJSONObject("match") ?: JSONObject()
        val league = leagueOf(match)
        val status = matchStatus(match)
        val home = match.optString("O1", "Domicile")
        val away = match.optString("O2", "Extérieur")
        clearContent()
        sectionTitle("Détail du match", "$league · PES virtuel")

        // En-tête : ligue, statut, logos, score et heure — mêmes briques que
        // la fiche réelle, aux couleurs PES.
        val hero = cardColumn().apply { background = worldCardBackground(PES_ACCENT) }
        val leagueRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        leagueRow.addView(logoView(feedLogoUrl(match, "CHIMG", "LI", "logo_leagues"), league, 20), LinearLayout.LayoutParams(dp(20), dp(20)))
        leagueRow.addView(label(league.uppercase(java.util.Locale.FRENCH), 10f, MUTED, bold = true).apply {
            setPadding(dp(6), 0, 0, 0)
            maxLines = 1
            ellipsize = android.text.TextUtils.TruncateAt.END
        }, LinearLayout.LayoutParams(0, -2, 1f))
        leagueRow.addView(worldPill(false, true), LinearLayout.LayoutParams(-2, -2).apply { leftMargin = dp(6) })
        leagueRow.addView(statusPill(status), LinearLayout.LayoutParams(-2, -2).apply { leftMargin = dp(6) })
        hero.addView(leagueRow)
        hero.addView(label(kickoff(match.optLong("S", 0)), 10f, MUTED).withMargin(top = 3))

        val scoreline = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        scoreline.addView(teamBlock(home, feedLogoUrl(match, "O1IMG", "O1I", "logo_teams"), awaySide = false),
            LinearLayout.LayoutParams(0, -2, 1f))
        scoreline.addView(label(feedScoreText(match, status), 15f, ACCENT_DARK, bold = true).apply {
            gravity = Gravity.CENTER
            setPadding(dp(10), dp(7), dp(10), dp(7))
            background = roundedFill(SOFT_PURPLE, 10)
        }, LinearLayout.LayoutParams(-2, -2).apply { leftMargin = dp(6); rightMargin = dp(6) })
        scoreline.addView(teamBlock(away, feedLogoUrl(match, "O2IMG", "O2I", "logo_teams"), awaySide = true),
            LinearLayout.LayoutParams(0, -2, 1f))
        hero.addView(scoreline, fullWidth().also { it.topMargin = dp(11); it.bottomMargin = dp(6) })
        content.addView(hero, fullWidth().also { it.bottomMargin = dp(4) })

        // Toutes les sélections cotées du flux, regroupées par marché.
        val markets = payload.optJSONArray("markets") ?: JSONArray()
        val groups = LinkedHashMap<String, MutableList<JSONObject>>()
        for (index in 0 until markets.length()) {
            val row = markets.optJSONObject(index) ?: continue
            groups.getOrPut(row.optString("market")) { mutableListOf() }.add(row)
        }
        if (groups.isEmpty()) {
            content.addView(messageCard("Aucune cote publiée pour ce match."), fullWidth())
        } else {
            content.addView(realSectionTitle("Cotes du flux"))
            for ((name, rows) in groups) {
                val card = cardColumn()
                card.addView(label(name, 12f, WHITE, bold = true))
                for (row in rows) {
                    val line = LinearLayout(this).apply {
                        orientation = LinearLayout.HORIZONTAL
                        gravity = Gravity.CENTER_VERTICAL
                    }
                    line.addView(label(row.optString("selection"), 11f, MUTED),
                        LinearLayout.LayoutParams(0, -2, 1f))
                    line.addView(label("cote ${row.optString("odds", "—")}", 11f, WHITE, bold = true))
                    card.addView(line, fullWidth().also { it.topMargin = dp(5) })
                }
                content.addView(card, fullWidth().also { it.bottomMargin = dp(6) })
            }
        }
        content.addView(label("Les probabilités du moteur Solana PES apparaissent après confirmation de l’analyse.",
            10f, MUTED).withMargin(top = 3))
        if (showAnalyze) {
            content.addView(actionButton("Analyser ce match — Solana PES") {
                pesDetailMatch?.let { showPesMatchDetail(it, includePrediction = true) }
            }, fullWidth().also { it.topMargin = dp(10) })
        }
    }

    private fun loadPesPrediction(matchId: String) {
        request("Vérification de l'accès à l'analyse PES…", showImmediately = true, task = {
            api.get("/api/pes/match/$matchId/prediction")
        }) { result ->
            val response = result.jsonOrNull()
            if (result.ok && response?.optBoolean("confirmation_required") == true) {
                val trial = response.optBoolean("trial_prediction")
                AlertDialog.Builder(this)
                    .setTitle(if (trial) "🎁 Confirmer la prédiction d’essai" else "Confirmer l’analyse Solana PES")
                    .setMessage(response.optString("message") + lastCreditNotice(
                        trial,
                        response.optInt("credits_remaining", -1),
                        response.optInt("credits_to_use", 1)))
                    .setNegativeButton("Annuler", null)
                    .setPositiveButton(if (trial) "Confirmer l’essai" else "Confirmer et utiliser 1 crédit") { _, _ ->
                        request("Analyse Solana PES du match…", showImmediately = true, task = {
                            api.post("/api/pes/match/$matchId/prediction",
                                JSONObject().put("confirmation_token", response.optString("confirmation_token")))
                        }) { confirmed -> renderPesPrediction(confirmed, matchId) }
                    }
                    .show()
                return@request
            }
            renderPesPrediction(result, matchId)
        }
    }

    private fun renderPesPrediction(result: ApiResult, matchId: String) {
        val response = result.jsonOrNull()
        val html = response?.optString("prediction_html").orEmpty()
        if (result.ok && response?.optBoolean("success") == true && html.isNotBlank()) {
            // Même écran que la page pronostic FIFA : le serveur produit le
            // HTML partagé, l'app le parse comme pour /match/<id>.
            val doc = org.jsoup.Jsoup.parse(html)
            doc.select("script,style,svg").remove()
            val zone = doc.selectFirst("#prediction-zone, .detail-prediction") ?: doc.body()
            analysisZone = zone
            analysisFallback = ""
            analysisMatchId = matchId
            analysisMatch = pesDetailMatch?.takeIf { it.optString("I") == matchId }
            renderPronosticScreen()
            return
        }
        val prediction = response?.optJSONObject("prediction")
        content.addView(realSectionTitle("Analyse Solana PES"))
        if (!result.ok || response?.optBoolean("success") != true || prediction == null) {
            val reason = response?.optString("error")?.takeIf { it.isNotBlank() && it != "null" }
                ?: result.errorMessage("Prédiction Solana PES momentanément indisponible.")
            content.addView(messageCard(reason), fullWidth().also { it.bottomMargin = dp(8) })
            return
        }
        val summary = cardColumn().apply { background = worldCardBackground(PES_ACCENT) }
        summary.addView(label("Moteur Solana PES · football virtuel", 13f, WHITE, bold = true))
        prediction.optString("generated_at").takeIf { it.isNotBlank() && it != "null" }?.let {
            summary.addView(label("Données moteur du $it", 10f, MUTED).withMargin(top = 5))
        }
        if (response.optBoolean("credit_charged")) {
            val balance = response.optInt("credits_remaining", -1)
            summary.addView(label("1 crédit de prédiction utilisé${if (balance >= 0) " · solde restant : $balance" else ""}",
                10f, LIME, bold = true).withMargin(top = 5))
            if (balance >= 0 && !isAdminAccount) {
                NotificationScheduler.handleCreditBalance(this, balance)
                refreshCreditBadge(balance)
            }
        } else if (response.optBoolean("trial_prediction")) {
            summary.addView(label("Prédiction d’essai utilisée · aucun crédit débité", 10f, LIME, bold = true)
                .withMargin(top = 5))
        } else {
            // Analyse servie sans nouveau débit : dire pourquoi, au lieu de
            // laisser croire que la prédiction PES est devenue gratuite.
            val freeNote = when (response.optString("free_reason")) {
                "admin" -> "Compte administrateur · analyse sans débit"
                "already_unlocked" -> "Prédiction déjà débloquée pour ce match · aucun nouveau crédit"
                "trial_used" -> "Prédiction d’essai déjà utilisée pour ce match · aucun crédit débité"
                else -> null
            }
            if (freeNote != null) summary.addView(label(freeNote, 10f, LIME, bold = true).withMargin(top = 5))
        }
        content.addView(summary, fullWidth().also { it.bottomMargin = dp(7) })

        val primary = prediction.optJSONObject("primary")
        if (primary != null) {
            val probability = primary.optDouble("probabilite", Double.NaN)
            val chance = if (probability.isNaN()) "—" else
                "${String.format(java.util.Locale.US, "%.1f", probability * 100)} %"
            val fair = primary.optDouble("cote_juste", Double.NaN)
            val oddsText = buildString {
                append("Cote ${primary.optString("cote", "—")}")
                if (!fair.isNaN()) append(" · juste ${"%.2f".format(java.util.Locale.US, fair)}")
                if (primary.optBoolean("value")) append(" · VALUE")
            }
            val mainPick = cardColumn().apply { background = worldCardBackground(LIME) }
            mainPick.addView(label("PRONOSTIC PRINCIPAL · SOLANA PES", 10f, LIME, bold = true))
            mainPick.addView(label(primary.optString("choix", "—"), 18f, WHITE, bold = true).withMargin(top = 5))
            mainPick.addView(label("${primary.optString("marche", "")}".trim() + " · $chance", 12f, WHITE).withMargin(top = 3))
            mainPick.addView(label(oddsText, 10f, MUTED).withMargin(top = 3))
            content.addView(mainPick, fullWidth().also { it.bottomMargin = dp(8) })
        }

        val markets = prediction.optJSONArray("markets") ?: JSONArray()
        var count = 0
        for (index in 0 until markets.length()) {
            val market = markets.optJSONObject(index) ?: continue
            val selections = market.optJSONArray("selections") ?: continue
            if (selections.length() == 0) continue
            val card = cardColumn()
            card.addView(label(market.optString("nom", market.optString("key", "Marché")), 12f, WHITE, bold = true))
            for (s in 0 until selections.length()) {
                val selection = selections.optJSONObject(s) ?: continue
                val probability = selection.optDouble("probabilite", Double.NaN)
                val chance = if (probability.isNaN() || probability <= 0) "—" else
                    "${String.format(java.util.Locale.US, "%.1f", probability * 100)} %"
                val line = LinearLayout(this).apply {
                    orientation = LinearLayout.HORIZONTAL
                    gravity = Gravity.CENTER_VERTICAL
                }
                line.addView(label(selection.optString("choix", "—"), 11f, MUTED),
                    LinearLayout.LayoutParams(0, -2, 1f))
                if (selection.optBoolean("value")) {
                    line.addView(label("VALUE ", 9f, LIME, bold = true))
                }
                line.addView(label(chance, 11f, WHITE, bold = true))
                val fair = selection.optDouble("cote_juste", Double.NaN)
                val detail = buildString {
                    append("cote ${selection.optString("cote", "—")}")
                    if (!fair.isNaN()) append(" · juste ${"%.2f".format(java.util.Locale.US, fair)}")
                }
                card.addView(line, fullWidth().also { it.topMargin = dp(5) })
                card.addView(label(detail, 9f, MUTED).withMargin(top = 1))
            }
            content.addView(card, fullWidth().also { it.bottomMargin = dp(6) })
            count++
        }
        if (count == 0) {
            content.addView(messageCard("Solana PES n’a publié aucun marché exploitable pour ce match."), fullWidth())
        }
        content.addView(label("Les probabilités sont des estimations, pas une garantie de résultat.",
            10f, MUTED).withMargin(top = 3))
    }

    /* ---------------------------------------------------------------------
     * Complément FotMob de la fiche réelle.
     * Chaque bloc est autonome : une composition absente n'empêche pas les
     * confrontations, et un match inconnu de FotMob ne change rien à l'écran.
     * ------------------------------------------------------------------ */

    private fun renderFotmobComplement(block: JSONObject, home: String, away: String, feedHasStats: Boolean) {
        var rendered = false

        block.optJSONObject("xg")?.let { xg ->
            val left = xg.optDouble("home", Double.NaN)
            val right = xg.optDouble("away", Double.NaN)
            if (!left.isNaN() && !right.isNaN()) {
                content.addView(realSectionTitle("Buts attendus"))
                content.addView(fotmobXgCard(home, away, left, right),
                    fullWidth().also { it.bottomMargin = dp(4) })
                rendered = true
            }
        }

        // Les groupes n'arrivent que si le flux 1xPlatform ne publie pas déjà
        // ses propres statistiques : on ne montre jamais deux fois la même chose.
        if (!feedHasStats) {
            val groups = block.optJSONArray("groups") ?: JSONArray()
            if (groups.length() > 0) {
                content.addView(realSectionTitle("Statistiques"))
                val card = cardColumn()
                var first = true
                for (index in 0 until groups.length()) {
                    val group = groups.optJSONObject(index) ?: continue
                    val rows = group.optJSONArray("rows") ?: continue
                    if (rows.length() == 0) continue
                    group.optString("title").trim().takeIf(String::isNotEmpty)?.let { title ->
                        card.addView(label(title, 10f, MUTED, bold = true).apply {
                            setPadding(0, if (first) 0 else dp(13), 0, dp(4))
                            letterSpacing = 0.06f
                        }, fullWidth())
                    }
                    for (rowIndex in 0 until rows.length()) {
                        rows.optJSONObject(rowIndex)?.let { card.addView(realStatRow(it), fullWidth()) }
                    }
                    first = false
                }
                content.addView(card, fullWidth().also { it.bottomMargin = dp(4) })
                rendered = true
            }
        }

        // Le récit du match : l'ordre des faits compte plus que leur nombre,
        // donc la feuille passe avant les compositions.
        val timeline = block.optJSONArray("timeline") ?: JSONArray()
        if (timeline.length() > 0) {
            renderFotmobTimeline(timeline)
            rendered = true
        }

        val momentum = block.optJSONArray("momentum") ?: JSONArray()
        if (momentum.length() > 0) {
            renderFotmobMomentum(momentum, home, away)
            rendered = true
        }

        val shots = block.optJSONArray("shots") ?: JSONArray()
        if (shots.length() > 0) {
            renderFotmobShots(shots, home, away)
            rendered = true
        }

        val lineups = block.optJSONArray("lineups") ?: JSONArray()
        if (lineups.length() >= 2) {
            renderFotmobLineups(block, lineups)
            rendered = true
        }

        val h2h = block.optJSONArray("h2h") ?: JSONArray()
        if (h2h.length() > 0) {
            renderFotmobH2h(h2h)
            rendered = true
        }

        if (rendered) {
            content.addView(label("Complément FotMob · données indicatives", 10f, MUTED).apply {
                gravity = Gravity.CENTER
            }, fullWidth().also { it.topMargin = dp(5) })
        }
    }

    /** xG face à face : deux valeurs, puis une barre partagée. */
    private fun fotmobXgCard(home: String, away: String, left: Double, right: Double): View {
        val card = cardColumn()
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        fun side(name: String, value: Double): LinearLayout = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            addView(label(name, 10f, MUTED, bold = true).apply {
                gravity = Gravity.CENTER
                maxLines = 1
                ellipsize = android.text.TextUtils.TruncateAt.END
            }, fullWidth())
            addView(label(String.format(java.util.Locale.US, "%.2f", value), 24f, WHITE, bold = true), fullWidth())
        }
        row.addView(side(home, left), LinearLayout.LayoutParams(0, -2, 1f))
        row.addView(label("xG", 10f, MUTED, bold = true).apply {
            gravity = Gravity.CENTER
            setPadding(dp(10), 0, dp(10), 0)
            letterSpacing = 0.1f
        }, LinearLayout.LayoutParams(-2, -2))
        row.addView(side(away, right), LinearLayout.LayoutParams(0, -2, 1f))
        card.addView(row, fullWidth())

        val total = (left + right).coerceAtLeast(0.0001)
        val bar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            background = roundedFill(SOFT, 3)
        }
        bar.addView(View(this).apply { setBackgroundColor(REAL_ACCENT) },
            LinearLayout.LayoutParams(0, dp(5), (left / total).toFloat().coerceAtLeast(0.001f)))
        bar.addView(View(this).apply { setBackgroundColor(Color.rgb(154, 166, 189)) },
            LinearLayout.LayoutParams(0, dp(5), (right / total).toFloat().coerceAtLeast(0.001f)))
        card.addView(bar, fullWidth().also { it.topMargin = dp(8) })
        return card
    }

    /* ---------------------------------------------------------------------
     * Feuille de match, momentum et plan de tir.
     * Trois lectures différentes du même match : ce qui s'est passé, qui
     * poussait, et d'où sont partis les tirs. Chacune peut manquer seule.
     * ------------------------------------------------------------------ */

    private fun fotmobEventLabel(kind: String): String = when (kind) {
        "goal" -> "But"
        "own_goal" -> "CSC"
        "yellow" -> "Jaune"
        "red" -> "Rouge"
        "sub" -> "Changement"
        "var" -> "VAR"
        else -> kind.replace('_', ' ').replaceFirstChar { it.uppercase() }
    }

    private fun fotmobEventColor(kind: String): Int = when (kind) {
        "goal", "own_goal" -> WHITE
        "yellow" -> WARN
        "red" -> DANGER
        else -> MUTED
    }

    private fun renderFotmobTimeline(rows: JSONArray) {
        content.addView(realSectionTitle("Feuille de match"))
        val card = cardColumn()
        val body = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val extra = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            visibility = View.GONE
        }

        var homeGoals = 0
        var awayGoals = 0
        var total = 0
        var placed = 0
        val visibleLimit = 7

        for (index in 0 until rows.length()) {
            val row = rows.optJSONObject(index) ?: continue
            val kind = row.optString("kind").trim()
            val side = row.optString("side").trim()
            val player = row.optString("player").trim()
            val detail = row.optString("detail").trim()
            val minuteText = row.optString("minute").trim().ifEmpty {
                val raw = row.optDouble("minute", Double.NaN)
                if (raw.isNaN()) "" else raw.toInt().toString()
            }
            if (kind.isEmpty() && player.isEmpty()) continue

            val goal = kind == "goal" || kind == "own_goal"
            if (goal) {
                // Un CSC crédite le camp opposé au joueur qui le marque.
                val scorerSide = if (kind == "own_goal") {
                    if (side == "home") "away" else "home"
                } else side
                if (scorerSide == "home") homeGoals++ else awayGoals++
            }

            val line = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                setPadding(0, dp(7), 0, dp(7))
            }

            val stripeColor = when {
                goal && kind == "own_goal" -> DANGER
                side == "home" -> REAL_ACCENT
                side == "away" -> Color.rgb(122, 160, 255)
                else -> LINE
            }
            line.addView(View(this).apply { setBackgroundColor(stripeColor) },
                LinearLayout.LayoutParams(dp(3), dp(16)).apply { rightMargin = dp(9) })

            line.addView(label(if (minuteText.isEmpty()) "—" else "${minuteText.trimEnd('\'')}'", 11f, MUTED, bold = true).apply {
                gravity = Gravity.RIGHT or Gravity.CENTER_VERTICAL
            }, LinearLayout.LayoutParams(dp(32), -2).apply { rightMargin = dp(9) })

            val text = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
            val head = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
            }
            if (kind.isNotEmpty()) {
                head.addView(label(fotmobEventLabel(kind), 11f, fotmobEventColor(kind), bold = true).apply {
                    setPadding(0, 0, dp(6), 0)
                })
            }
            if (player.isNotEmpty()) {
                head.addView(label(player, 12f, WHITE).apply {
                    maxLines = 1
                    ellipsize = android.text.TextUtils.TruncateAt.END
                }, LinearLayout.LayoutParams(0, -2, 1f))
            } else {
                head.addView(View(this), LinearLayout.LayoutParams(0, -2, 1f))
            }
            text.addView(head, fullWidth())
            if (detail.isNotEmpty()) {
                val detailText = if (kind == "sub") "Sortie : $detail" else detail
                text.addView(label(detailText, 10f, MUTED).apply {
                    maxLines = 2
                    ellipsize = android.text.TextUtils.TruncateAt.END
                }, fullWidth().also { it.topMargin = dp(2) })
            }
            line.addView(text, LinearLayout.LayoutParams(0, -2, 1f))

            if (goal) {
                line.addView(label("$homeGoals–$awayGoals", 10f, WHITE, bold = true).apply {
                    setPadding(dp(7), dp(2), dp(7), dp(2))
                    background = roundedFill(SOFT, 7)
                }, LinearLayout.LayoutParams(-2, -2).apply { leftMargin = dp(8) })
            }

            val spoken = buildString {
                if (minuteText.isNotEmpty()) append("${minuteText.trimEnd('\'')}e minute, ")
                append(fotmobEventLabel(kind))
                if (player.isNotEmpty()) append(", $player")
                if (goal) append(", $homeGoals à $awayGoals")
                if (detail.isNotEmpty()) append(", $detail")
            }
            line.contentDescription = spoken

            val target = if (placed < visibleLimit) body else extra
            if (placed > 0) {
                target.addView(View(this).apply { setBackgroundColor(LINE) },
                    LinearLayout.LayoutParams(-1, dp(1)))
            }
            target.addView(line, fullWidth())
            placed++
            total++
        }

        if (total == 0) return
        card.addView(body, fullWidth())
        card.addView(extra, fullWidth())

        if (total > visibleLimit) {
            val toggleText = label("Tous les faits du match", 12f, WHITE, bold = true)
            val chevron = label("▾", 13f, MUTED, bold = true)
            val toggle = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                setPadding(dp(12), dp(11), dp(12), dp(11))
                background = softBox(12)
                isClickable = true
                isFocusable = true
                setOnClickListener {
                    val open = extra.visibility != View.VISIBLE
                    extra.visibility = if (open) View.VISIBLE else View.GONE
                    toggleText.text = if (open) "Réduire la feuille de match" else "Tous les faits du match"
                    chevron.text = if (open) "▴" else "▾"
                }
            }
            toggle.addView(toggleText, LinearLayout.LayoutParams(0, -2, 1f))
            toggle.addView(chevron)
            card.addView(toggle, fullWidth().also { it.topMargin = dp(10) })
        }
        content.addView(card, fullWidth().also { it.bottomMargin = dp(4) })
    }

    private fun renderFotmobMomentum(rows: JSONArray, home: String, away: String) {
        val values = ArrayList<Pair<Float, Float>>()
        for (index in 0 until rows.length()) {
            val point = rows.optJSONObject(index) ?: continue
            val minute = point.optDouble("minute", Double.NaN)
            val value = point.optDouble("value", Double.NaN)
            if (minute.isNaN() || value.isNaN()) continue
            values.add(minute.toFloat() to value.toFloat())
        }
        if (values.size < 10) return
        values.sortBy { it.first }

        content.addView(realSectionTitle("Momentum"))
        val card = cardColumn()

        card.addView(MomentumView(this).apply {
            homeColor = REAL_ACCENT
            awayColor = Color.rgb(122, 160, 255)
            surfaceColor = SOFT
            lineColor = LINE
            setPoints(values)
        }, fullWidth())

        // Parts de temps fortes : au-dessus de +10 pour l'un, sous −10 pour
        // l'autre. Le seuil évite de compter un frémissement comme une vague.
        var homeStrong = 0
        var awayStrong = 0
        for ((_, value) in values) {
            if (value >= 10f) homeStrong++
            if (value <= -10f) awayStrong++
        }
        val strong = (homeStrong + awayStrong).coerceAtLeast(1)
        val homePercent = Math.round(homeStrong * 100f / strong)
        val awayPercent = Math.max(0, 100 - homePercent)

        fun momentChip(name: String, percent: Int, color: Int): LinearLayout = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(8), dp(4), dp(8), dp(4))
            background = roundedFill(SOFT, 999)
            addView(View(this@MainActivity).apply {
                background = GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(color) }
            }, LinearLayout.LayoutParams(dp(7), dp(7)).apply { rightMargin = dp(5) })
            addView(label(name, 10f, MUTED, bold = true).apply {
                maxLines = 1
                ellipsize = android.text.TextUtils.TruncateAt.END
            }, LinearLayout.LayoutParams(0, -2, 1f))
            addView(label("$percent %", 10f, WHITE, bold = true).apply { setPadding(dp(5), 0, 0, 0) })
        }
        val legend = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        legend.addView(momentChip(home, homePercent, REAL_ACCENT),
            LinearLayout.LayoutParams(0, -2, 1f).apply { rightMargin = dp(6) })
        legend.addView(momentChip(away, awayPercent, Color.rgb(122, 160, 255)),
            LinearLayout.LayoutParams(0, -2, 1f))
        card.addView(legend, fullWidth().also { it.topMargin = dp(10) })

        val axis = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(dp(8), dp(4), dp(8), 0)
        }
        axis.addView(label("0'", 9f, MUTED), LinearLayout.LayoutParams(0, -2, 1f))
        axis.addView(label("${values.last().first.toInt()}'", 9f, MUTED).apply { gravity = Gravity.RIGHT },
            LinearLayout.LayoutParams(0, -2, 1f))
        card.addView(axis, fullWidth())
        card.addView(label(
            "Lecture : au-dessus du centre, la pression de $home ; en dessous, celle de $away.",
            10f, MUTED
        ).withMargin(top = 6), fullWidth())
        content.addView(card, fullWidth().also { it.bottomMargin = dp(4) })
    }

    private fun renderFotmobShots(rows: JSONArray, home: String, away: String) {
        val bySide = LinkedHashMap<String, MutableList<ShotMapView.Shot>>()
        bySide["home"] = ArrayList()
        bySide["away"] = ArrayList()
        for (index in 0 until rows.length()) {
            val row = rows.optJSONObject(index) ?: continue
            val side = row.optString("side").trim()
            val bucket = bySide[side] ?: continue
            val x = row.optDouble("x", Double.NaN)
            val y = row.optDouble("y", Double.NaN)
            if (x.isNaN() || y.isNaN()) continue
            val result = row.optString("result").trim().lowercase(java.util.Locale.ROOT)
            bucket.add(
                ShotMapView.Shot(
                    x = x.toFloat(),
                    y = y.toFloat(),
                    xg = row.optDouble("xg", 0.0).takeUnless(Double::isNaN)?.toFloat() ?: 0f,
                    goal = result == "goal" || result == "but",
                    onTarget = row.optBoolean("on_target") || row.optInt("on_target") == 1
                )
            )
        }
        if (bySide.values.all { it.isEmpty() }) return

        content.addView(realSectionTitle("Tirs"))
        for (side in listOf("home", "away")) {
            val shots = bySide[side] ?: continue
            if (shots.isEmpty()) continue
            val name = if (side == "home") home else away
            val onTarget = shots.count { it.onTarget || it.goal }
            val totalXg = shots.sumOf { it.xg.toDouble() }

            val card = cardColumn()
            val head = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
            }
            head.addView(label(name, 12f, WHITE, bold = true).apply {
                maxLines = 1
                ellipsize = android.text.TextUtils.TruncateAt.END
            }, LinearLayout.LayoutParams(0, -2, 1f))
            head.addView(label(
                "${shots.size} tirs · $onTarget cadrés · xG ${String.format(java.util.Locale.US, "%.2f", totalXg)}",
                10f, MUTED, bold = true
            ))
            card.addView(head, fullWidth())

            card.addView(ShotMapView(this).apply { setShots(shots) },
                fullWidth().also { it.topMargin = dp(10) })

            val legend = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                setPadding(0, dp(9), 0, 0)
            }
            fun shotLegend(filled: Boolean, color: Int, text: String) {
                legend.addView(View(this).apply {
                    background = GradientDrawable().apply {
                        shape = GradientDrawable.OVAL
                        if (filled) setColor(color)
                        else {
                            setColor(Color.TRANSPARENT)
                            setStroke(dp(1).coerceAtLeast(1), Color.WHITE)
                        }
                    }
                }, LinearLayout.LayoutParams(dp(8), dp(8)).apply { rightMargin = dp(5) })
                legend.addView(label(text, 9f, MUTED, bold = true).apply { setPadding(0, 0, dp(14), 0) })
            }
            shotLegend(true, Color.rgb(198, 245, 110), "But")
            shotLegend(true, Color.WHITE, "Cadré")
            shotLegend(false, Color.WHITE, "À côté")
            card.addView(legend, fullWidth())

            content.addView(card, fullWidth().also { it.bottomMargin = dp(4) })
        }
    }

    /** Légende des deux camps, terrain en perspective, puis liste dépliable. */
    private fun renderFotmobLineups(block: JSONObject, lineups: JSONArray) {
        val header = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(4), dp(18), 0, dp(8))
        }
        header.addView(label("COMPOSITIONS", 11f, MUTED, bold = true).apply { letterSpacing = 0.1f },
            LinearLayout.LayoutParams(0, -2, 1f))
        header.addView(label("FOTMOB", 8f, REAL_INK, bold = true).apply {
            setPadding(dp(5), dp(2), dp(5), dp(2))
            background = roundedFill(REAL_ACCENT, 5)
            letterSpacing = 0.06f
        })
        content.addView(header)

        val card = cardColumn()
        val legend = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        var legendCount = 0
        for (index in 0 until lineups.length()) {
            val team = lineups.optJSONObject(index) ?: continue
            val text = listOf(team.optString("team").trim(), team.optString("formation").trim())
                .filter(String::isNotEmpty).joinToString(" · ")
            if (text.isEmpty()) continue
            val chip = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                setPadding(dp(8), dp(4), dp(8), dp(4))
                background = roundedFill(SOFT, 999)
            }
            chip.addView(View(this).apply {
                background = GradientDrawable().apply {
                    shape = GradientDrawable.OVAL
                    setColor(if (team.optString("side") == "away") Color.rgb(122, 160, 255) else REAL_ACCENT)
                }
            }, LinearLayout.LayoutParams(dp(7), dp(7)).apply { rightMargin = dp(5) })
            chip.addView(label(text, 10f, MUTED, bold = true).apply {
                maxLines = 1
                ellipsize = android.text.TextUtils.TruncateAt.END
            }, LinearLayout.LayoutParams(0, -2, 1f))
            legend.addView(chip, LinearLayout.LayoutParams(0, -2, 1f).apply { if (legendCount > 0) leftMargin = dp(6) })
            legendCount++
        }
        if (legendCount > 0) card.addView(legend, fullWidth())

        val homePitch = fotmobPitchTeam(lineups, "home")
        val awayPitch = fotmobPitchTeam(lineups, "away")
        if (block.optBoolean("pitch") && homePitch != null && awayPitch != null) {
            val pitch = RealPitchView(this).apply {
                homeTeam = homePitch
                awayTeam = awayPitch
            }
            card.addView(pitch, fullWidth().also { it.topMargin = dp(10) })
        }

        val list = fotmobLineupList(lineups).apply { visibility = View.GONE }
        val toggleText = label("Liste des joueurs", 12f, WHITE, bold = true)
        val chevron = label("▾", 13f, MUTED, bold = true)
        val toggle = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(12), dp(11), dp(12), dp(11))
            background = softBox(12)
            isClickable = true
            isFocusable = true
            setOnClickListener {
                val open = list.visibility != View.VISIBLE
                list.visibility = if (open) View.VISIBLE else View.GONE
                toggleText.text = if (open) "Masquer les joueurs" else "Liste des joueurs"
                chevron.text = if (open) "▴" else "▾"
            }
        }
        toggle.addView(toggleText, LinearLayout.LayoutParams(0, -2, 1f))
        toggle.addView(chevron)
        card.addView(toggle, fullWidth().also { it.topMargin = dp(12) })
        card.addView(list, fullWidth())
        content.addView(card, fullWidth().also { it.bottomMargin = dp(4) })
    }

    private fun fotmobPitchTeam(lineups: JSONArray, side: String): RealPitchView.Team? {
        for (index in 0 until lineups.length()) {
            val team = lineups.optJSONObject(index) ?: continue
            if (team.optString("side") != side) continue
            val playersJson = team.optJSONArray("players") ?: return null
            val players = ArrayList<RealPitchView.Player>(playersJson.length())
            for (playerIndex in 0 until playersJson.length()) {
                val player = playersJson.optJSONObject(playerIndex) ?: continue
                val x = player.optDouble("px", Double.NaN)
                val y = player.optDouble("py", Double.NaN)
                if (x.isNaN() || y.isNaN()) return null
                players.add(RealPitchView.Player(
                    number = player.optString("number").trim(),
                    name = player.optString("name").trim(),
                    short = player.optString("short").trim(),
                    x = x.toFloat(),
                    y = y.toFloat(),
                    rating = fotmobRating(player)
                ))
            }
            if (players.isEmpty()) return null
            return RealPitchView.Team(
                side = side,
                name = team.optString("team").trim(),
                formation = team.optString("formation").trim(),
                players = players
            )
        }
        return null
    }

    private fun fotmobRating(player: JSONObject): String? = when (val value = player.opt("rating")) {
        is Number -> String.format(java.util.Locale.US, "%.1f", value.toDouble())
        is String -> value.trim().takeIf { it.isNotEmpty() && it != "null" }
        else -> null
    }

    private fun fotmobLineupList(lineups: JSONArray): View {
        val grid = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(0, dp(8), 0, dp(2))
        }
        var columns = 0
        for (index in 0 until lineups.length()) {
            val team = lineups.optJSONObject(index) ?: continue
            val players = team.optJSONArray("players") ?: continue
            val column = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
            val title = listOf(team.optString("team").trim(), team.optString("formation").trim())
                .filter(String::isNotEmpty).joinToString(" · ")
            column.addView(label(title, 11f, WHITE, bold = true).apply {
                maxLines = 1
                ellipsize = android.text.TextUtils.TruncateAt.END
            }, fullWidth())
            for (playerIndex in 0 until players.length()) {
                val player = players.optJSONObject(playerIndex) ?: continue
                val row = LinearLayout(this).apply {
                    orientation = LinearLayout.HORIZONTAL
                    gravity = Gravity.CENTER_VERTICAL
                    setPadding(0, dp(3), 0, 0)
                }
                row.addView(label(player.optString("number").trim(), 10f, MUTED, bold = true),
                    LinearLayout.LayoutParams(dp(20), -2))
                row.addView(label(player.optString("name").trim(), 10f, MUTED).apply {
                    maxLines = 1
                    ellipsize = android.text.TextUtils.TruncateAt.END
                }, LinearLayout.LayoutParams(0, -2, 1f))
                fotmobRating(player)?.let { rating ->
                    row.addView(label(rating, 9f, Color.rgb(245, 181, 68), bold = true).apply {
                        setPadding(dp(4), 0, 0, 0)
                    })
                }
                column.addView(row, fullWidth())
            }
            grid.addView(column, LinearLayout.LayoutParams(0, -2, 1f).apply { if (columns > 0) leftMargin = dp(12) })
            columns++
        }
        return grid
    }

    private fun renderFotmobH2h(history: JSONArray) {
        content.addView(realSectionTitle("Confrontations"))
        val card = cardColumn()
        for (index in 0 until history.length()) {
            val game = history.optJSONObject(index) ?: continue
            if (index > 0) {
                card.addView(View(this).apply { setBackgroundColor(LINE) },
                    LinearLayout.LayoutParams(-1, dp(1)).apply { topMargin = dp(9); bottomMargin = dp(9) })
            }
            val meta = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
            }
            meta.addView(label(fotmobDate(game.optString("date")), 10f, MUTED, bold = true),
                LinearLayout.LayoutParams(0, -2, 1f))
            game.optString("league").trim().takeIf(String::isNotEmpty)?.let { league ->
                meta.addView(label(league, 9f, MUTED).apply {
                    gravity = Gravity.RIGHT
                    maxLines = 1
                    ellipsize = android.text.TextUtils.TruncateAt.END
                }, LinearLayout.LayoutParams(0, -2, 1f))
            }
            card.addView(meta, fullWidth())

            val line = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
            }
            line.addView(label(game.optString("home").trim(), 11f, WHITE, bold = true).apply {
                gravity = Gravity.RIGHT
                maxLines = 1
                ellipsize = android.text.TextUtils.TruncateAt.END
            }, LinearLayout.LayoutParams(0, -2, 1f))
            line.addView(label(game.optString("score").trim().ifBlank { "—" }, 11f, ACCENT_DARK, bold = true).apply {
                gravity = Gravity.CENTER
                setPadding(dp(8), dp(3), dp(8), dp(3))
                background = roundedFill(SOFT_PURPLE, 8)
            }, LinearLayout.LayoutParams(-2, -2).apply { leftMargin = dp(8); rightMargin = dp(8) })
            line.addView(label(game.optString("away").trim(), 11f, WHITE, bold = true).apply {
                maxLines = 1
                ellipsize = android.text.TextUtils.TruncateAt.END
            }, LinearLayout.LayoutParams(0, -2, 1f))
            card.addView(line, fullWidth().also { it.topMargin = dp(3) })
        }
        content.addView(card, fullWidth().also { it.bottomMargin = dp(4) })
    }

    private fun fotmobDate(raw: String): String {
        val parts = raw.trim().split("-")
        return if (parts.size == 3 && parts[0].length == 4) "${parts[2]}/${parts[1]}/${parts[0]}" else raw.trim()
    }

    private fun showMatchDetail(match: JSONObject) {
        val id = match.optString("I")
        noteScreen("match:$id") { showMatchDetail(match) }
        clearContent()
        sectionTitle("Détail du match", leagueOf(match))
        val card = cardColumn()
        val home = match.optString("O1", "Domicile")
        val away = match.optString("O2", "Extérieur")
        val homeBlock = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; gravity = Gravity.CENTER; addView(logoView(feedLogoUrl(match, "O1IMG", "O1I", "logo_teams"), home, 44), LinearLayout.LayoutParams(dp(44), dp(44))); addView(label(home, 15f, WHITE, bold = true).apply { gravity = Gravity.CENTER; maxLines = 2; ellipsize = android.text.TextUtils.TruncateAt.END }.withMargin(top = 5)) }
        val awayBlock = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; gravity = Gravity.CENTER; addView(logoView(feedLogoUrl(match, "O2IMG", "O2I", "logo_teams"), away, 44), LinearLayout.LayoutParams(dp(44), dp(44))); addView(label(away, 15f, WHITE, bold = true).apply { gravity = Gravity.CENTER; maxLines = 2; ellipsize = android.text.TextUtils.TruncateAt.END }.withMargin(top = 5)) }
        val teams = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        teams.addView(homeBlock, LinearLayout.LayoutParams(0, -2, 1f))
        teams.addView(label("VS", 11f, MUTED, bold = true).apply { setPadding(dp(8), 0, dp(8), 0) })
        teams.addView(awayBlock, LinearLayout.LayoutParams(0, -2, 1f))
        card.addView(teams)
        val leagueRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL; setPadding(0, dp(8), 0, 0) }
        leagueRow.addView(logoView(feedLogoUrl(match, "CHIMG", "LI", "logo_leagues"), leagueOf(match), 22), LinearLayout.LayoutParams(dp(22), dp(22)))
        sportLogoUrl(match).takeIf(String::isNotBlank)?.let { leagueRow.addView(logoView(it, sportOf(match), 18), LinearLayout.LayoutParams(dp(18), dp(18)).apply { leftMargin = dp(5) }) }
        leagueRow.addView(label("${leagueOf(match)} · ${sportOf(match)}", 11f, LIME).apply { setPadding(dp(6), 0, 0, 0) })
        card.addView(leagueRow)
        card.addView(label("${matchStatus(match)} · ${kickoff(match.optLong("S", 0))}", 12f, MUTED).withMargin(top = 8))
        feedScoreText(match, matchStatus(match)).takeIf { it != "VS" }?.let { text ->
            card.addView(label("Score · $text", 15f, LIME, bold = true).withMargin(top = 8))
        }
        val odds = odds1x2(match)
        card.addView(label("Cotes 1X2 · ${odds.ifBlank { "indisponibles" }}", 13f, WHITE).withMargin(top = 8))
        content.addView(card, fullWidth().also { it.bottomMargin = dp(12) })
        // Une seule action principale, puis les actions secondaires regroupées
        // dans un menu unique pour ne pas noyer le parcours.
        val alreadyAnalyzed = analysisZone != null && analysisMatchId == id
        content.addView(actionButton(if (alreadyAnalyzed) "Voir mon analyse" else "Analyser ce match") {
            if (alreadyAnalyzed) renderPronosticScreen() else requestMatchAnalysis(match)
        }, fullWidth().also { it.bottomMargin = dp(10) })
        val actions = mutableListOf<View>()
        if (hasSession()) {
            actions.add(menuRow(R.drawable.ic_bell, "Suivre ce match", "Alertes et rappel du coup d’envoi") { toggleFollow(match) })
        } else {
            actions.add(menuRow(R.drawable.ic_bell, "Se connecter pour suivre ce match", "Alertes et suivi personnalisé") {
                showLogin("Connectez-vous pour suivre ce match et recevoir ses alertes.")
            })
        }
        actions.add(menuRow(R.drawable.ic_trend, "Cotes et statistiques", "Cotes bookmaker et données du match") { showMatchAnalytics(match) })
        actions.add(menuRow(R.drawable.ic_image, "Créer l’image du match", "Enregistrer l’affiche dans ma galerie") { saveMatchImage(match) })
        actions.add(menuRow(R.drawable.ic_code, "Partager le lien du match", null) { shareMatch(match) })
        actions.add(menuRow(
            R.drawable.ic_spark,
            if (hasSession()) "Poser une question à l’assistant" else "Se connecter pour poser une question",
            "Explication personnalisée de ce match"
        ) {
            if (hasSession()) showAssistant("Analyse le match ${match.optString("O1")} contre ${match.optString("O2")}")
            else showLogin("Connectez-vous pour utiliser l’assistant.")
        })
        content.addView(actionGroup(actions), fullWidth())
        tutorialAnchors["match.follow"] = actions.firstOrNull() ?: content
    }

    private fun shareMatch(match: JSONObject) {
        val share = Intent(Intent.ACTION_SEND).apply {
            type = "text/plain"
            putExtra(Intent.EXTRA_SUBJECT, "${match.optString("O1")} vs ${match.optString("O2")}")
            putExtra(Intent.EXTRA_TEXT, "$SERVER_ORIGIN/match/${match.optString("I")}")
        }
        startActivity(Intent.createChooser(share, "Partager le match"))
    }

    private fun showMatchAnalytics(match: JSONObject) {
        val id = match.optString("I")
        request("Chargement des statistiques et des cotes…", longRunning = true, task = { loadMatchPage(id) }) { result ->
            val document = org.jsoup.Jsoup.parse(result.body)
            val analytics = document.selectFirst("#detail-analytics")
            noteScreen("analytics:$id") { showMatchAnalytics(match) }
            clearContent()
            sectionTitle("Cotes et données du match", "Tableaux natifs repris depuis le serveur ORACXPRED")
            if (analytics == null) {
                content.addView(messageCard(result.errorMessage("Les statistiques détaillées ne sont pas disponibles pour ce match.")))
                return@request
            }
            analytics.select("script,style,svg,canvas,button").remove()
            analytics.select("h3,h4").forEach { heading -> content.addView(label(heading.text(), 14f, LIME, bold = true).withMargin(top = 12, bottom = 6)) }
            analytics.select("table").forEach { table ->
                val rows = table.select("tr")
                val headers = rows.firstOrNull()?.select("th,td")?.map { it.text().trim() }.orEmpty()
                rows.drop(1).forEach { row ->
                    val cells = row.select("th,td").map { it.text().trim() }
                    if (cells.isEmpty()) return@forEach
                    val card = cardColumn()
                    card.addView(label(cells[0], 14f, WHITE, bold = true))
                    if (cells.size == 3 && headers.size == 3) {
                        val values = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
                        (1..2).forEach { index ->
                            val valueCard = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(9), dp(7), dp(9), dp(7)); background = softBox(10) }
                            valueCard.addView(label(headers[index], 10f, MUTED))
                            valueCard.addView(label(cells.getOrElse(index) { "—" }, 13f, LIME, bold = true).withMargin(top = 3))
                            values.addView(valueCard, LinearLayout.LayoutParams(0, -2, 1f).apply { if (index == 2) leftMargin = dp(7) })
                        }
                        card.addView(values, fullWidth().also { it.topMargin = dp(8) })
                    } else if (cells.size > 1) {
                        val values = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
                        cells.drop(1).forEachIndexed { offset, value ->
                            val index = offset + 1
                            values.addView(label("${headers.getOrNull(index)?.ifBlank { "Valeur ${index}" } ?: "Valeur ${index}"}\n$value", 12f, if (offset == 0) LIME else WHITE, bold = offset == 0), LinearLayout.LayoutParams(0, -2, 1f).apply { if (offset > 0) leftMargin = dp(8) })
                        }
                        card.addView(values, fullWidth().also { it.topMargin = dp(7) })
                    }
                    content.addView(card, fullWidth().also { it.bottomMargin = dp(7) })
                }
            }
            if (analytics.select("table tr").isEmpty()) content.addView(messageCard("Aucune cote ni statistique tabulaire disponible."))
            content.addView(label("Données présentées : statistiques du match et cotes bookmaker disponibles.", 11f, MUTED).withMargin(top = 8))
            content.addView(secondaryButton("Retour au match") { showMatchDetail(match) }, fullWidth().also { it.topMargin = dp(10) })
        }
    }

    private fun requestMatchAnalysis(match: JSONObject) {
        val matchId = match.optString("I")
        analysisMatch = match
        request("Chargement des détails et vérification de l’accès…", longRunning = true, task = { loadMatchPage(matchId) }) { result ->
            if (result.status == 401 || result.body.contains("Se connecter") && !hasSession()) {
                showLogin("Connectez-vous pour consulter cette analyse.")
                return@request
            }
            val doc = org.jsoup.Jsoup.parse(result.body)
            val zone = doc.selectFirst("#prediction-zone, .detail-prediction")
            if (zone != null && zone.text().contains("Plus de prédictions disponibles", ignoreCase = true)) {
                // Ni essai ni crédit : le serveur renvoie les forfaits, on les
                // présente nativement plutôt que comme un bloc de texte.
                showOffers(origin = "analysis", matchId = matchId)
                return@request
            }
            val token = zone?.selectFirst("input[name=confirmation_token]")?.attr("value")
            if (!token.isNullOrBlank()) {
                val prompt = zone.text().ifBlank { "La consultation peut utiliser un crédit ou votre essai gratuit." }
                val usingTrial = prompt.contains("essai gratuit", ignoreCase = true) ||
                    prompt.contains("essai d’essai", ignoreCase = true)
                AlertDialog.Builder(this)
                    .setTitle(if (usingTrial) "🎁 Utiliser votre prédiction d’essai" else "Confirmer l’analyse")
                    .setMessage(prompt)
                    .setNegativeButton("Annuler", null)
                    .setPositiveButton("Confirmer et analyser") { _, _ ->
                        request("Calcul de l’analyse IA…", longRunning = true, task = { api.postForm("/match/$matchId", mapOf("confirmation_token" to token)) }) { analysis ->
                            // Le jeton vient d'être consommé : la page en cache ne sert plus.
                            invalidateMatchPage()
                            if (analysis.body.contains("essai utilisée", ignoreCase = true)) {
                                trialPredictionAvailable = false
                                invalidateSessionCaches()
                            }
                            showMatchAnalysisText(analysis.body, analysis.errorMessage("L’analyse n’a pas pu être chargée."), matchId)
                        }
                    }.show()
            } else {
                val zoneText = zone?.text().orEmpty()
                when {
                    // Accès déjà payé (essai ou crédit consommé sur ce match) ou
                    // compte administrateur : le serveur renvoie directement la
                    // prédiction structurée, sans jeton de confirmation.
                    zone != null && zone.selectFirst(".pl-consensus, .pl-model, .pl-prob, .pl-provenance") != null ->
                        showMatchAnalysisText(result.body, result.errorMessage("L’analyse n’a pas pu être chargée."), matchId)
                    zoneText.contains("Connectez-vous", ignoreCase = true) || zoneText.contains("Se connecter", ignoreCase = true) ->
                        showLogin("Connectez-vous pour consulter cette analyse.")
                    zoneText.contains("désactivé", ignoreCase = true) -> {
                        clearContent()
                        sectionTitle("Compte désactivé", "Accès aux prédictions suspendu")
                        content.addView(messageCard(zoneText), fullWidth())
                    }
                    else -> {
                        val text = zoneText.takeIf(String::isNotBlank)
                            ?: doc.selectFirst("main")?.text()?.takeIf(String::isNotBlank)
                            ?: doc.body().text()
                        showAnalysisNative(text, "Analyse du match", matchId)
                    }
                }
            }
        }
    }

    private fun showMatchAnalysisText(html: String, fallback: String, matchId: String) {
        if (html.isBlank()) { showAnalysisNative(fallback, "Analyse du match", matchId); return }
        val doc = org.jsoup.Jsoup.parse(html)
        doc.select("script,style,svg").remove()
        val zone = doc.selectFirst("#prediction-zone, .detail-prediction") ?: doc.body()
        renderPredictionScreen(zone, fallback, matchId)
    }

    private fun renderPredictionScreen(zone: org.jsoup.nodes.Element, fallback: String, matchId: String) {
        // L’analyse reste en mémoire : pronostic et analyse détaillée sont deux
        // écrans du même chargement, sans nouvelle requête ni second crédit.
        analysisZone = zone
        analysisFallback = fallback
        analysisMatchId = matchId
        analysisMatch = analysisMatch?.takeIf { it.optString("I") == matchId } ?: findCurrentMatch(matchId)
        renderPronosticScreen()
    }

    private fun renderPronosticScreen() {
        val zone = analysisZone
        if (zone == null) { showAnalysisHub(); return }
        val matchId = analysisMatchId.orEmpty()
        noteScreen("pronostic:$matchId") { renderPronosticScreen() }
        updateNavActive("analysis")
        clearContent()

        fun capitalize(value: String): String =
            if (value.isBlank()) value
            else value.substring(0, 1).uppercase(java.util.Locale.FRENCH) + value.substring(1)
        fun fmt1(value: Double?): String =
            value?.let { String.format(java.util.Locale.FRANCE, "%.1f", it) } ?: "—"
        fun blendColor(base: Int, tint: Int, ratio: Float): Int {
            val r = ratio.coerceIn(0f, 1f)
            return Color.rgb(
                (Color.red(base) * (1 - r) + Color.red(tint) * r).toInt(),
                (Color.green(base) * (1 - r) + Color.green(tint) * r).toInt(),
                (Color.blue(base) * (1 - r) + Color.blue(tint) * r).toInt()
            )
        }
        fun clockOf(seconds: Long): String = if (seconds <= 0) "—" else
            java.text.SimpleDateFormat("HH:mm", java.util.Locale.FRANCE).format(java.util.Date(seconds * 1000L))

        val match = findCurrentMatch(matchId)
        val status = match?.let(::matchStatus).orEmpty()

        // ---- Ce que dit le consensus (même source que le site) ----
        val consensus = zone.selectFirst(".pl-consensus")
        val consensusEmpty = consensus?.hasClass("empty") == true
        val selection = consensus?.selectFirst("b")?.text().orEmpty().ifBlank { "Analyse disponible" }
        val consensusLine = consensus?.selectFirst("span")?.text().orEmpty()
        val confidenceText = consensus?.selectFirst("em")?.text().orEmpty()

        val provenanceText = zone.selectFirst(".pl-provenance small")?.text().orEmpty()
        val provenanceSpan = zone.selectFirst(".pl-provenance span")?.text().orEmpty()
        val activeEnginesLine = zone.selectFirst(".pl-count")?.text().orEmpty()
        val feedSource = provenanceSpan.substringBefore(" · ").trim()
        val fallbackLeague = provenanceText.substringBefore(" · ").trim()
        val fallbackHome = provenanceText.substringBefore(" vs ").substringAfter(" · ").trim()
        val fallbackAway = provenanceText.substringAfter(" vs ").substringBefore(" · ").trim()
        val imageHome = match?.optString("O1").orEmpty().ifBlank { fallbackHome.ifBlank { "Équipe domicile" } }
        val imageAway = match?.optString("O2").orEmpty().ifBlank { fallbackAway.ifBlank { "Équipe extérieur" } }
        val imageLeague = match?.let(::leagueOf) ?: fallbackLeague.ifBlank { "Football" }

        // Moteur unique (CALIBRE, Solana PES) : le détail finit par
        // « · Estimation <moteur> » au lieu de « · Accord x/y ».
        val imageMarket = consensusLine.substringBefore(" · Accord")
            .substringBefore(" · Estimation").trim().ifBlank { "Pronostic" }
        val imageAgreement = Regex("Accord\\s+([0-9]+/[0-9]+)", RegexOption.IGNORE_CASE)
            .find(consensusLine)?.groupValues?.getOrNull(1).orEmpty()
        val imageProbability = Regex("([0-9]+(?:[.,][0-9]+)?)\\s*%")
            .find(confidenceText)?.groupValues?.getOrNull(1).orEmpty()
        val imageFairOdds = Regex("Cote juste\\s*([0-9]+(?:[.,][0-9]+)?)", RegexOption.IGNORE_CASE)
            .find(confidenceText)?.groupValues?.getOrNull(1).orEmpty()
        val imageLine = imageMarket.substringAfter(" · ", "")
            .takeIf { it.replace(',', '.').toDoubleOrNull() != null }
        val imageQuote = match?.let { resolveBookQuote(it, imageMarket, selection, imageLine) }

        val imageProviders = LinkedHashSet<String>()
        val modelCards = zone.select(".pl-model")
        val activeModelCards = modelCards.filter {
            it.hasClass("good") || it.selectFirst("header span")?.text()?.contains("ACTIF", ignoreCase = true) == true
        }
        (activeModelCards.ifEmpty { modelCards }).forEach { provider ->
            provider.selectFirst("header b")?.text()?.trim()?.takeIf(String::isNotBlank)?.let(imageProviders::add)
        }
        val imageProvidersJson = JSONArray().apply { imageProviders.forEach { put(it) } }

        val imagePick = JSONObject()
            .put("home", imageHome)
            .put("away", imageAway)
            .put("league", imageLeague)
            .put("kickoff", match?.let { kickoff(it.optLong("S", 0)) }.orEmpty())
            .put("home_logo", match?.let { feedLogoUrl(it, "O1IMG", "O1I", "logo_teams") }.orEmpty())
            .put("away_logo", match?.let { feedLogoUrl(it, "O2IMG", "O2I", "logo_teams") }.orEmpty())
            .put("league_logo", match?.let { feedLogoUrl(it, "CHIMG", "LI", "logo_leagues") }.orEmpty())
            .put("market", imageMarket)
            .put("selection", selection)
            .put("line", imageLine.orEmpty())
            .put("probability", imageProbability)
            .put("agreement", imageAgreement)
            .put("fair_odds", imageFairOdds)
            .put("book_odds", imageQuote?.odds.orEmpty())
            .put("bookmaker_market_indicator", imageQuote?.indicator.orEmpty())
            .put("bookmaker_market_status", if (imageQuote != null) "matched" else "")
            .put("odds_1x2", match?.let(::odds1x2Json) ?: JSONArray())
            .put("providers", imageProvidersJson)
        predictionImageData = JSONObject()
            .put("document_kind", "match")
            .put("total_odds", imageQuote?.odds.orEmpty())
            .put("picks", JSONArray().put(imagePick))
        predictionImageMatchId = matchId

        // ---- Données chiffrées réutilisées par le verdict et les preuves ----
        val probabilityValue = imageProbability.replace(',', '.').toDoubleOrNull()
        val quoteValue = imageQuote?.odds?.replace(',', '.')?.toDoubleOrNull()
        val edgePoints = if (probabilityValue != null && quoteValue != null && quoteValue > 1.0) {
            probabilityValue - 100.0 / quoteValue
        } else null
        val agreementParts = imageAgreement.split("/")
        val agreedCount = agreementParts.getOrNull(0)?.toIntOrNull()
        val totalEngines = agreementParts.getOrNull(1)?.toIntOrNull()
        val plainVerdict = plainBetPhrase(
            imageMarket, selection, imageLine?.replace(',', '.')?.toDoubleOrNull(), imageHome, imageAway
        )

        val expectedBars = zone.selectFirst(".pl-team-scores")?.select("b")?.mapNotNull {
            it.text().replace(',', '.').toDoubleOrNull()
        } ?: emptyList()
        val homeXg = expectedBars.getOrNull(0)
        val awayXg = expectedBars.getOrNull(1)
        val totalXg = if (homeXg != null && awayXg != null) homeXg + awayXg else null

        val pitchBlock = zone.selectFirst(".pl-pitch-oracle")
        val pitchProof = pitchBlock?.selectFirst(".po-proof")?.text()?.trim().orEmpty()
        val backtestPrecision = Regex("précision\\s*([0-9]+(?:[.,][0-9]+)?)\\s*%", RegexOption.IGNORE_CASE)
            .find(pitchProof)?.groupValues?.getOrNull(1)?.let { "$it %" }
        val modelMatchLine = pitchBlock?.select(".po-head span")?.map { it.text().trim() }
            ?.firstOrNull { it.contains("match", ignoreCase = true) && it.any(Char::isDigit) }
        val modelMatchValue = modelMatchLine?.let {
            Regex("([0-9][0-9\\s.,]*)").find(it)?.groupValues?.getOrNull(1)?.trim()
        }

        // ---- 1. Verdict : une seule réponse au centre ----
        val hero = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(18), dp(16), dp(18), dp(18))
            background = GradientDrawable(
                GradientDrawable.Orientation.TL_BR,
                intArrayOf(
                    blendColor(PANEL, GRADIENT_START, 0.05f),
                    blendColor(PANEL, GRADIENT_END, 0.03f)
                )
            ).apply {
                cornerRadius = dp(24).toFloat()
                setStroke(dp(1), LINE)
            }
            elevation = dp(3).toFloat()
        }

        fun statusPill(text: String, color: Int): TextView = label(text.uppercase(java.util.Locale.FRENCH), 9f, color, bold = true).apply {
            setPadding(dp(9), dp(4), dp(9), dp(4))
            background = GradientDrawable().apply {
                setColor(blendColor(PANEL, color, 0.14f))
                cornerRadius = dp(30).toFloat()
                setStroke(dp(1), blendColor(LINE, color, 0.45f))
            }
        }

        val leagueRow = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
        leagueRow.addView(
            label(imageLeague.uppercase(java.util.Locale.FRENCH), 9f, MUTED, bold = true).apply {
                letterSpacing = 0.12f
                maxLines = 1
                ellipsize = android.text.TextUtils.TruncateAt.END
            },
            LinearLayout.LayoutParams(0, -2, 1f)
        )
        if (status.isNotBlank()) {
            leagueRow.addView(
                statusPill(status, if (status == "En direct") LIVE_TEXT else MUTED),
                LinearLayout.LayoutParams(-2, -2).apply { leftMargin = dp(8) }
            )
        }
        hero.addView(leagueRow, fullWidth())

        fun crest(logoUrl: String, name: String): View {
            if (logoUrl.isNotBlank()) return logoView(logoUrl, name, 48)
            return TextView(this).apply {
                text = name.trim().take(1).uppercase(java.util.Locale.FRENCH)
                textSize = 18f
                setTextColor(WHITE)
                typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
                gravity = Gravity.CENTER
                background = GradientDrawable().apply {
                    shape = GradientDrawable.OVAL
                    setColor(SOFT_PURPLE)
                    setStroke(dp(1), LINE)
                }
            }
        }
        fun teamBlock(name: String, logoUrl: String): LinearLayout = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            addView(crest(logoUrl, name), LinearLayout.LayoutParams(dp(48), dp(48)))
            addView(label(name, 11f, WHITE, bold = true).apply {
                gravity = Gravity.CENTER
                maxLines = 2
            }, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(7) })
        }

        val teamsRow = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
        teamsRow.addView(
            teamBlock(imageHome, match?.let { feedLogoUrl(it, "O1IMG", "O1I", "logo_teams") }.orEmpty()),
            LinearLayout.LayoutParams(0, -2, 1f)
        )
        val scoreColumn = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
        }
        scoreColumn.addView(label(
            match?.let { feedScoreText(it, status) } ?: "VS", 22f, WHITE, bold = true
        ).apply { gravity = Gravity.CENTER })
        scoreColumn.addView(label(
            status.ifBlank { "Analyse" }.uppercase(java.util.Locale.FRENCH),
            9f,
            if (status == "En direct") LIVE_TEXT else MUTED,
            bold = true
        ).apply { gravity = Gravity.CENTER }, LinearLayout.LayoutParams(-2, -2).apply { topMargin = dp(2) })
        teamsRow.addView(scoreColumn, LinearLayout.LayoutParams(dp(88), -2))
        teamsRow.addView(
            teamBlock(imageAway, match?.let { feedLogoUrl(it, "O2IMG", "O2I", "logo_teams") }.orEmpty()),
            LinearLayout.LayoutParams(0, -2, 1f)
        )
        hero.addView(teamsRow, fullWidth().also { it.topMargin = dp(14) })

        hero.addView(
            label("CE QUE LES MODÈLES VOIENT", 9f, MUTED, bold = true).apply {
                gravity = Gravity.CENTER
                letterSpacing = 0.12f
            },
            fullWidth().also { it.topMargin = dp(18) }
        )
        if (consensusEmpty) {
            hero.addView(label("Les moteurs ne s’accordent pas", 19f, WHITE, bold = true).apply {
                gravity = Gravity.CENTER
            }, fullWidth().also { it.topMargin = dp(7) })
            hero.addView(
                label("Aucun choix commun à deux moteurs : pas de conseil fiable à afficher. Les estimations restent consultables dans le détail.", 11f, MUTED).apply {
                    gravity = Gravity.CENTER
                },
                fullWidth().also { it.topMargin = dp(5) }
            )
        } else {
            val verdictView = label(capitalize(plainVerdict.ifBlank { selection }), 19f, WHITE, bold = true).apply {
                gravity = Gravity.CENTER
                setLineSpacing(dp(2).toFloat(), 1f)
            }
            hero.addView(verdictView, fullWidth().also { it.topMargin = dp(7) })
            pulseSelection(verdictView)
            hero.addView(label("$imageMarket · $selection", 11f, MUTED).apply {
                gravity = Gravity.CENTER
            }, fullWidth().also { it.topMargin = dp(5) })
        }

        if (!consensusEmpty) {
            val ringRow = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER
            }
            probabilityValue?.let { value ->
                ringRow.addView(
                    ConfidenceRingView(this, value.toFloat(), LIME, blendColor(LINE, PANEL, 0.45f), WHITE),
                    LinearLayout.LayoutParams(dp(66), dp(66))
                )
            }
            val metaColumn = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
            if (agreedCount != null && totalEngines != null) {
                metaColumn.addView(label("$agreedCount moteurs sur $totalEngines d’accord", 11f, WHITE, bold = true))
            }
            val oddsBits = listOfNotNull(
                imageQuote?.odds?.takeIf(String::isNotBlank)?.let { "cote réelle $it" },
                imageFairOdds.takeIf(String::isNotBlank)?.let { "juste $it" }
            )
            if (oddsBits.isNotEmpty()) {
                metaColumn.addView(
                    label(oddsBits.joinToString(" · "), 10f, MUTED),
                    LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(2) }
                )
            }
            if (edgePoints != null && edgePoints > 0) {
                metaColumn.addView(
                    label("valeur +${fmt1(edgePoints)} pts", 10f, SUCCESS, bold = true).apply {
                        setPadding(dp(9), dp(3), dp(9), dp(3))
                        background = roundedFill(blendColor(PANEL, SUCCESS, 0.14f), 20)
                    },
                    LinearLayout.LayoutParams(-2, -2).apply { topMargin = dp(5) }
                )
            }
            ringRow.addView(metaColumn, LinearLayout.LayoutParams(0, -2, 1f).apply { leftMargin = dp(14) })
            hero.addView(ringRow, fullWidth().also { it.topMargin = dp(14) })
            // Contrôle de forme : la même ligne que le site, sur l'écran où
            // l'on décide. Vert quand la forme soutient le conseil, ambre
            // quand elle le contredit, gris quand elle reste proche.
            zone.selectFirst(".pl-form-check")?.let { check ->
                val checkText = check.text().trim()
                if (checkText.isNotBlank()) {
                    val tone = when (check.attr("data-tone")) {
                        "warn" -> WARN
                        "good" -> SUCCESS
                        else -> MUTED
                    }
                    hero.addView(
                        label(checkText, 10f, tone).apply {
                            setLineSpacing(dp(2).toFloat(), 1f)
                            setPadding(dp(9), dp(5), dp(9), dp(5))
                            background = roundedFill(blendColor(PANEL, tone, 0.10f), 9)
                        },
                        fullWidth().also { it.topMargin = dp(8) }
                    )
                }
            }
        }
        content.addView(hero, fullWidth().also { it.bottomMargin = dp(10) })

        // ---- 2. Trois preuves chiffrées, pas de promesse en l’air ----
        fun proofTile(value: String, caption: String): View = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setPadding(dp(8), dp(12), dp(8), dp(12))
            background = softBox(16)
            addView(label(value, 17f, WHITE, bold = true))
            addView(
                label(caption.uppercase(java.util.Locale.FRENCH), 8f, MUTED, bold = true).apply {
                    gravity = Gravity.CENTER
                    maxLines = 2
                },
                LinearLayout.LayoutParams(-2, -2).apply { topMargin = dp(3) }
            )
        }
        val proofTiles = mutableListOf<Pair<String, String>>()
        totalXg?.let { proofTiles.add(fmt1(it) to "buts attendus") }
        backtestPrecision?.let { proofTiles.add(it to "précision backtest") }
        modelMatchValue?.takeIf(String::isNotBlank)?.let { proofTiles.add(it to "matchs du modèle") }
        if (proofTiles.isEmpty() && agreedCount != null && totalEngines != null) {
            proofTiles.add("$agreedCount/$totalEngines" to "moteurs d’accord")
        }
        if (proofTiles.isNotEmpty()) {
            val tileRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
            proofTiles.take(3).forEachIndexed { index, (value, caption) ->
                val params = LinearLayout.LayoutParams(0, -2, 1f)
                if (index > 0) params.leftMargin = dp(6)
                tileRow.addView(proofTile(value, caption), params)
            }
            content.addView(tileRow, fullWidth().also { it.bottomMargin = dp(10) })
        }

        // ---- 3. Horaires réels du match virtuel ----
        fun hourCell(value: String, caption: String): View = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setPadding(dp(6), dp(10), dp(6), dp(10))
            background = softBox(14)
            addView(label(value, 13f, WHITE, bold = true).apply { gravity = Gravity.CENTER })
            addView(
                label(caption.uppercase(java.util.Locale.FRENCH), 8f, MUTED, bold = true).apply { gravity = Gravity.CENTER },
                LinearLayout.LayoutParams(-2, -2).apply { topMargin = dp(2) }
            )
        }
        val durationMinutes: Double? = match?.let { m ->
            if (sportOf(m) != "Football") null else {
                val league = imageLeague.lowercase(java.util.Locale.ROOT)
                if (league.contains("penalty") || league.contains("shootout")) 1.5 else 7.0
            }
        }
        val startSeconds = match?.optLong("S", 0) ?: 0L
        val endSeconds = if (startSeconds > 0 && durationMinutes != null) {
            startSeconds + (durationMinutes * 60).toLong()
        } else 0L
        val durationLabel = durationMinutes?.let {
            if (it == it.toInt().toDouble()) "${it.toInt()} min" else "${fmt1(it)} min"
        } ?: "—"
        val hoursRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        hoursRow.addView(hourCell(clockOf(startSeconds), "Début"), LinearLayout.LayoutParams(0, -2, 1f))
        hoursRow.addView(hourCell(durationLabel, "Durée FIFA"), LinearLayout.LayoutParams(0, -2, 1f).apply { leftMargin = dp(6) })
        hoursRow.addView(hourCell(clockOf(endSeconds), "Fin prévue"), LinearLayout.LayoutParams(0, -2, 1f).apply { leftMargin = dp(6) })
        content.addView(hoursRow, fullWidth().also { it.bottomMargin = dp(10) })

        // ---- 4. Forme récente telle que l'historique FC la publie ----
        val formTeams = zone.select(".pl-history-team").mapNotNull { team ->
            val name = team.selectFirst("h5")?.text()?.trim().orEmpty()
            val results = team.select(".pl-history-result").mapNotNull { cell ->
                cell.text().trim().take(1).uppercase(java.util.Locale.FRENCH)
                    .takeIf { it.isNotBlank() }
            }
            if (name.isBlank() || results.isEmpty()) null else name to results
        }
        if (formTeams.isNotEmpty()) {
            val form = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                setPadding(dp(14), dp(12), dp(14), dp(12))
                background = softBox(16)
            }
            form.addView(label("FORME RÉCENTE · CONTEXTE FC MATCHDAY", 9f, MUTED, bold = true).apply { letterSpacing = 0.1f })
            formTeams.take(2).forEach { (name, results) ->
                val row = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
                row.addView(
                    label(name, 11f, WHITE, bold = true).apply {
                        maxLines = 1
                        ellipsize = android.text.TextUtils.TruncateAt.END
                    },
                    LinearLayout.LayoutParams(0, -2, 1f)
                )
                val sequence = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
                results.takeLast(5).forEach { code ->
                    val color = when (code) {
                        "V", "W" -> SUCCESS
                        "N" -> WARN
                        else -> DANGER
                    }
                    sequence.addView(
                        label(code, 9f, color, bold = true).apply {
                            gravity = Gravity.CENTER
                            background = roundedFill(blendColor(PANEL, color, 0.18f), 6)
                        },
                        LinearLayout.LayoutParams(dp(19), dp(19)).apply { leftMargin = dp(4) }
                    )
                }
                row.addView(sequence)
                form.addView(row, fullWidth().also { it.topMargin = dp(8) })
            }
            content.addView(form, fullWidth().also { it.bottomMargin = dp(10) })
        }

        // ---- 5. Le détail, découpé en couches à faire glisser ----
        val layers = mutableListOf<LinearLayout>()
        val layerWidth = (resources.displayMetrics.widthPixels - contentSidePadding() * 2 - dp(26))
            .coerceAtLeast(dp(240))

        fun layerCard(title: String, badge: String): LinearLayout = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16), dp(14), dp(16), dp(16))
            minimumHeight = dp(250)
            background = GradientDrawable().apply {
                setColor(PANEL)
                cornerRadius = dp(22).toFloat()
                setStroke(dp(1), LINE)
            }
            val head = LinearLayout(this@MainActivity).apply { gravity = Gravity.CENTER_VERTICAL }
            head.addView(
                label(title.uppercase(java.util.Locale.FRENCH), 9f, MUTED, bold = true).apply { letterSpacing = 0.12f },
                LinearLayout.LayoutParams(0, -2, 1f)
            )
            head.addView(label(badge, 9f, MUTED, bold = true))
            addView(head, LinearLayout.LayoutParams(-1, -2))
        }

        fun weightedBar(percent: Float, color: Int, heightDp: Int = 7): View {
            val bounded = percent.coerceIn(0f, 100f).coerceAtLeast(0.5f)
            val track = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                background = roundedFill(blendColor(LINE, PANEL, 0.40f), heightDp / 2)
                clipToOutline = true
            }
            track.addView(
                View(this@MainActivity).apply { background = roundedFill(color, heightDp / 2) },
                LinearLayout.LayoutParams(0, dp(heightDp), bounded)
            )
            track.addView(
                View(this@MainActivity),
                LinearLayout.LayoutParams(0, dp(heightDp), (100f - bounded).coerceAtLeast(0f))
            )
            return track
        }

        // Couche 1 · profil de force
        val radarAxes = mutableListOf<String>()
        val radarHome = mutableListOf<Float>()
        val radarAway = mutableListOf<Float>()
        zone.select(".pl-radar-values > div").forEach { row ->
            if (row.hasClass("pl-radar-values-head")) return@forEach
            val name = row.selectFirst("span")?.text()?.trim().orEmpty()
            val home = row.selectFirst("b.home")?.text()?.removeSuffix("%")?.replace(',', '.')?.toFloatOrNull()
            val away = row.selectFirst("b.away")?.text()?.removeSuffix("%")?.replace(',', '.')?.toFloatOrNull()
            if (name.isNotBlank() && home != null && away != null) {
                radarAxes.add(name)
                radarHome.add(home)
                radarAway.add(away)
            }
        }
        if (radarAxes.size >= 3) {
            val card = layerCard("Forces des équipes", "profil des modèles")
            card.addView(
                RadarChartView(
                    this, radarAxes, radarHome.toFloatArray(), radarAway.toFloatArray(),
                    HOME_SIDE, AWAY_SIDE, blendColor(LINE, PANEL, 0.35f), MUTED
                ),
                LinearLayout.LayoutParams(-1, dp(196)).apply { topMargin = dp(6) }
            )
            val legend = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER }
            fun legendItem(name: String, color: Int, dashed: Boolean): LinearLayout = LinearLayout(this).apply {
                gravity = Gravity.CENTER_VERTICAL
                addView(LegendLineView(this@MainActivity, color, dashed), LinearLayout.LayoutParams(dp(24), dp(10)))
                addView(
                    label(name.take(16), 9f, WHITE, bold = true),
                    LinearLayout.LayoutParams(-2, -2).apply { leftMargin = dp(5) }
                )
            }
            legend.addView(legendItem(imageHome, HOME_SIDE, false))
            legend.addView(
                legendItem(imageAway, AWAY_SIDE, true),
                LinearLayout.LayoutParams(-2, -2).apply { leftMargin = dp(16) }
            )
            card.addView(legend, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(2) })
            layers.add(card)
        }

        // Couche 2 · projection de buts et issue 1X2
        val probRows = zone.select(".pl-prob")
        if (totalXg != null || probRows.isNotEmpty()) {
            val card = layerCard("Projection de buts", totalXg?.let { "total ${fmt1(it)}" } ?: "1X2")
            if (homeXg != null && awayXg != null && totalXg != null) {
                val trio = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER }
                fun xgCell(value: Double, caption: String, color: Int): LinearLayout = LinearLayout(this).apply {
                    orientation = LinearLayout.VERTICAL
                    gravity = Gravity.CENTER
                    addView(label(fmt1(value), 24f, color, bold = true))
                    addView(
                        label(caption.take(12).uppercase(java.util.Locale.FRENCH), 8f, MUTED, bold = true).apply { gravity = Gravity.CENTER },
                        LinearLayout.LayoutParams(-2, -2).apply { topMargin = dp(2) }
                    )
                }
                trio.addView(xgCell(homeXg, imageHome, HOME_SIDE), LinearLayout.LayoutParams(0, -2, 1f))
                trio.addView(xgCell(totalXg, "Total", WHITE), LinearLayout.LayoutParams(0, -2, 1f))
                trio.addView(xgCell(awayXg, imageAway, AWAY_SIDE), LinearLayout.LayoutParams(0, -2, 1f))
                card.addView(trio, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(12) })
            }
            if (probRows.isNotEmpty()) {
                card.addView(
                    label("QUI VA GAGNER ?", 9f, MUTED, bold = true).apply { letterSpacing = 0.1f },
                    LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(16) }
                )
                probRows.forEach { row ->
                    val name = row.selectFirst("div span")?.text().orEmpty()
                    val value = row.selectFirst("div b")?.text().orEmpty()
                    val percent = value.removeSuffix("%").replace(',', '.').toFloatOrNull() ?: 0f
                    // Même code couleur que le radar : domicile corail, nul ambre,
                    // extérieur indigo. La couleur encode l'issue, pas la décoration.
                    val outcomeColor = when {
                        name.equals(imageHome, ignoreCase = true) -> HOME_SIDE
                        name.contains("nul", ignoreCase = true) -> DRAW_SIDE
                        name.equals(imageAway, ignoreCase = true) -> AWAY_SIDE
                        else -> LIME
                    }
                    val head = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
                    head.addView(label(name, 10f, WHITE), LinearLayout.LayoutParams(0, -2, 1f))
                    head.addView(label(value, 11f, WHITE, bold = true))
                    card.addView(head, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(9) })
                    card.addView(weightedBar(percent, outcomeColor), LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(4) })
                }
            }
            layers.add(card)
        }

        // Couche 3 · la preuve Pitch Oracle, sans l’embellir
        val proofRows = Regex(
            "(1X2|total|pair\\s*/\\s*impair|score exact)\\s*·\\s*précision\\s*([0-9]+(?:[.,][0-9]+)?)\\s*%\\s*contre\\s*([0-9]+(?:[.,][0-9]+)?)\\s*%",
            RegexOption.IGNORE_CASE
        ).findAll(pitchProof).map { matchFound ->
            Triple(
                matchFound.groupValues[1].lowercase(java.util.Locale.FRENCH),
                matchFound.groupValues[2].replace(',', '.').toFloatOrNull() ?: 0f,
                matchFound.groupValues[3].replace(',', '.').toFloatOrNull() ?: 0f
            )
        }.toList()
        val pitchEdges = pitchBlock?.select(".po-edge")?.mapNotNull { edge ->
            val spans = edge.select("span")
            val name = spans.getOrNull(0)?.text()?.trim().orEmpty()
            val probability = spans.getOrNull(1)?.text()?.trim().orEmpty()
            val odds = edge.selectFirst("b")?.text()?.trim().orEmpty()
            val margin = edge.selectFirst("em")?.text()?.trim().orEmpty()
            if (name.isBlank() || margin.isBlank()) null else PitchEdge(name, odds, probability, margin)
        } ?: emptyList()
        if (pitchProof.isNotBlank() || pitchEdges.isNotEmpty()) {
            val card = layerCard("Preuve Pitch Oracle", modelMatchValue?.let { "backtest · $it" } ?: "backtest")
            proofRows.take(2).forEach { (marketName, modelRate, baseRate) ->
                val readableMarket = when (marketName) {
                    "total" -> "Total de buts"
                    "pair / impair" -> "Pair / impair"
                    "score exact" -> "Score exact"
                    else -> marketName
                }
                card.addView(
                    label(readableMarket.uppercase(java.util.Locale.FRENCH), 9f, WHITE, bold = true).apply { letterSpacing = 0.08f },
                    LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(12) }
                )
                val modelHead = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
                modelHead.addView(label("Précision du modèle", 10f, MUTED), LinearLayout.LayoutParams(0, -2, 1f))
                modelHead.addView(label("${fmt1(modelRate.toDouble())} %", 10f, LIME, bold = true))
                card.addView(modelHead, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(6) })
                card.addView(
                    weightedBar(modelRate, LIME),
                    LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(3) }
                )
                val baseHead = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
                baseHead.addView(label("Référence (cotes seules)", 10f, MUTED), LinearLayout.LayoutParams(0, -2, 1f))
                baseHead.addView(label("${fmt1(baseRate.toDouble())} %", 10f, MUTED, bold = true))
                card.addView(baseHead, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(6) })
                card.addView(
                    weightedBar(baseRate, blendColor(LINE, MUTED, 0.55f)),
                    LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(3) }
                )
            }
            if (proofRows.isEmpty() && pitchProof.isNotBlank()) {
                card.addView(
                    label(pitchProof.removePrefix("Backtest publié par le service — "), 10f, MUTED).apply {
                        setLineSpacing(dp(2).toFloat(), 1f)
                    },
                    LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(12) }
                )
            } else if (proofRows.size > 2) {
                card.addView(
                    label("+ ${proofRows.size - 2} autres marchés documentés", 9f, MUTED),
                    LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(8) }
                )
            }
            if (pitchEdges.isNotEmpty()) {
                card.addView(
                    label("COMPARAISON AUX COTES DU MARCHÉ", 9f, MUTED, bold = true).apply { letterSpacing = 0.1f },
                    LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(16) }
                )
                pitchEdges.take(4).forEach { edge ->
                    val row = LinearLayout(this).apply {
                        orientation = LinearLayout.VERTICAL
                        setPadding(dp(10), dp(8), dp(10), dp(8))
                        background = softBox(10)
                    }
                    val head = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
                    head.addView(
                        label(edge.name, 10f, WHITE, bold = true).apply {
                            maxLines = 1
                            ellipsize = android.text.TextUtils.TruncateAt.END
                        },
                        LinearLayout.LayoutParams(0, -2, 1f)
                    )
                    head.addView(
                        label(edge.margin, 10f, if (edge.margin.startsWith("+")) SUCCESS else DANGER, bold = true)
                    )
                    row.addView(head)
                    val detail = listOf(edge.probability, edge.odds).filter(String::isNotBlank).joinToString(" · ")
                    if (detail.isNotBlank()) {
                        row.addView(label(detail, 9f, MUTED), LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(2) })
                    }
                    card.addView(row, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(6) })
                }
            }
            layers.add(card)
        }

        // Couche 4 · marchés parcourus par les modèles
        val quickMarkets = zone.select(".pl-quick-market")
        val graphRows = zone.select(".pl-graph-row")
            .filter { it.attr("data-category") != "1x2" }
        if (quickMarkets.isNotEmpty() || graphRows.isNotEmpty()) {
            val card = layerCard("Marchés évalués", "estimations croisées")
            fun marketRow(name: String, percent: String, note: String, highlight: Boolean) {
                val value = percent.removeSuffix("%").replace(',', '.').toFloatOrNull() ?: 0f
                val row = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
                val head = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
                head.addView(
                    label(name, 10f, WHITE, bold = true).apply {
                        maxLines = 1
                        ellipsize = android.text.TextUtils.TruncateAt.END
                    },
                    LinearLayout.LayoutParams(0, -2, 1f)
                )
                head.addView(label(percent, 11f, if (highlight) LIME else WHITE, bold = true))
                row.addView(head)
                row.addView(
                    weightedBar(value, if (highlight) LIME else blendColor(LINE, MUTED, 0.30f), 5),
                    LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(4) }
                )
                if (note.isNotBlank()) {
                    row.addView(label(note, 8f, MUTED), LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(3) })
                }
                card.addView(row, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(10) })
            }
            quickMarkets.take(2).forEach { marketCard ->
                val title = marketCard.selectFirst("h4")?.text()?.trim().orEmpty()
                if (title.isNotBlank()) {
                    card.addView(
                        label(title.uppercase(java.util.Locale.FRENCH), 9f, ACCENT_DARK, bold = true).apply { letterSpacing = 0.08f },
                        LinearLayout.LayoutParams(-1, -2).apply { topMargin = if (card.childCount > 1) dp(14) else dp(12) }
                    )
                }
                marketCard.select(".pl-quick-pick").take(3).forEachIndexed { index, pick ->
                    marketRow(
                        pick.selectFirst("span")?.text().orEmpty(),
                        pick.selectFirst("b")?.text().orEmpty(),
                        pick.selectFirst("small")?.text().orEmpty(),
                        index == 0
                    )
                }
            }
            if (graphRows.isNotEmpty()) {
                card.addView(
                    label("AUTRES MARCHÉS", 9f, MUTED, bold = true).apply { letterSpacing = 0.1f },
                    LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(16) }
                )
                graphRows.take(4).forEach { row ->
                    val line = row.selectFirst(".pl-graph-label")
                    marketRow(
                        line?.selectFirst("span")?.text().orEmpty(),
                        line?.selectFirst("b")?.text().orEmpty(),
                        row.selectFirst("small")?.text().orEmpty(),
                        false
                    )
                }
            }
            layers.add(card)
        }

        // Couche 5 · les cotes réellement proposées
        val realOdds = mutableListOf<Triple<String, String, Boolean>>()
        imageQuote?.odds?.takeIf(String::isNotBlank)?.let {
            realOdds.add(Triple("$imageMarket · $selection", it, true))
        }
        match?.let { m ->
            val found = oddsMap(m)
            found[1]?.let { realOdds.add(Triple("Vainqueur · $imageHome", it, false)) }
            found[2]?.let { realOdds.add(Triple("Match nul", it, false)) }
            found[3]?.let { realOdds.add(Triple("Vainqueur · $imageAway", it, false)) }
        }
        imageFairOdds.takeIf(String::isNotBlank)?.let {
            realOdds.add(Triple("Cote juste · sans marge", it, false))
        }
        if (realOdds.isNotEmpty()) {
            val card = layerCard("Cotes réelles", feedSource.take(20).ifBlank { "bookmaker" })
            realOdds.forEach { (name, odds, highlight) ->
                val row = LinearLayout(this).apply {
                    orientation = LinearLayout.HORIZONTAL
                    gravity = Gravity.CENTER_VERTICAL
                    setPadding(dp(10), dp(9), dp(10), dp(9))
                    background = if (highlight) GradientDrawable().apply {
                        setColor(blendColor(PANEL, LIME, 0.10f))
                        cornerRadius = dp(11).toFloat()
                        setStroke(dp(1), blendColor(LINE, LIME, 0.55f))
                    } else softBox(11)
                }
                row.addView(
                    label(name, 10f, if (highlight) WHITE else MUTED, bold = highlight).apply {
                        maxLines = 1
                        ellipsize = android.text.TextUtils.TruncateAt.END
                    },
                    LinearLayout.LayoutParams(0, -2, 1f)
                )
                row.addView(label(odds, 12f, if (highlight) LIME else WHITE, bold = true))
                card.addView(row, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(6) })
            }
            if (imageQuote != null) {
                card.addView(
                    label("Prix issus du flux du bookmaker, pas d’une estimation.", 9f, MUTED),
                    LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(12) }
                )
            }
            layers.add(card)
        }

        if (layers.isNotEmpty()) {
            val scroll = HorizontalScrollView(this).apply {
                isHorizontalScrollBarEnabled = false
                overScrollMode = View.OVER_SCROLL_NEVER
                clipToPadding = false
                setPadding(0, 0, dp(26), 0)
                isFocusable = true
                contentDescription = "Détails de l’analyse. Faites glisser horizontalement ou utilisez les commandes de navigation."
            }
            val layerRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
            layers.forEach { layer ->
                layerRow.addView(layer, LinearLayout.LayoutParams(layerWidth, -2).apply { rightMargin = dp(12) })
            }
            scroll.addView(layerRow)
            val step = layerWidth + dp(12)

            val dotsRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
            val dots = mutableListOf<View>()
            repeat(layers.size) { index ->
                val dot = View(this).apply {
                    background = roundedFill(if (index == 0) LIME else blendColor(LINE, PANEL, 0.50f), 3)
                }
                dots.add(dot)
                dotsRow.addView(dot, LinearLayout.LayoutParams(dp(6), dp(6)).apply { if (index > 0) leftMargin = dp(5) })
            }
            val layerCount = label("1 / ${layers.size}", 9f, MUTED, bold = true).apply {
                gravity = Gravity.CENTER
                minWidth = dp(34)
                contentDescription = "Volet 1 sur ${layers.size}"
            }
            fun sliderControl(glyph: String, description: String, direction: Int): TextView =
                label(glyph, 19f, WHITE, bold = true).apply {
                    gravity = Gravity.CENTER
                    setPadding(dp(7), 0, dp(7), 0)
                    background = softBox(20)
                    isClickable = true
                    isFocusable = true
                    contentDescription = description
                    setOnClickListener {
                        val current = ((scroll.scrollX + step / 2) / step).coerceIn(0, layers.lastIndex)
                        val target = (current + direction).coerceIn(0, layers.lastIndex)
                        scroll.smoothScrollTo(step * target, 0)
                    }
                }
            val controls = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                addView(sliderControl("‹", "Volet précédent", -1), LinearLayout.LayoutParams(dp(34), dp(34)))
                addView(layerCount, LinearLayout.LayoutParams(-2, dp(34)))
                addView(sliderControl("›", "Volet suivant", 1), LinearLayout.LayoutParams(dp(34), dp(34)))
            }
            val head = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
            head.addView(
                label("EXPLORER LE DÉTAIL", 9f, MUTED, bold = true).apply { letterSpacing = 0.14f },
                LinearLayout.LayoutParams(0, -2, 1f)
            )
            head.addView(controls)
            content.addView(head, fullWidth().also { it.topMargin = dp(6); it.bottomMargin = dp(8) })
            dotsRow.gravity = Gravity.CENTER
            content.addView(dotsRow, fullWidth().also { it.bottomMargin = dp(7) })

            scroll.setOnScrollChangeListener { _, scrollX, _, _, _ ->
                val index = ((scrollX + step / 2) / step).coerceIn(0, layers.size - 1)
                layerCount.text = "${index + 1} / ${layers.size}"
                layerCount.contentDescription = "Volet ${index + 1} sur ${layers.size}"
                dots.forEachIndexed { position, dot ->
                    dot.background = roundedFill(
                        if (position == index) LIME else blendColor(LINE, PANEL, 0.50f),
                        3
                    )
                }
            }
            content.addView(scroll, fullWidth().also { it.bottomMargin = dp(8) })
        }

        // ---- 6. Sources, limites, puis un seul geste principal ----
        val sourcesText = listOf(activeEnginesLine, provenanceSpan).filter(String::isNotBlank).joinToString(" · ")
        if (sourcesText.isNotBlank()) {
            content.addView(
                label("Sources · $sourcesText", 9f, MUTED).apply { setLineSpacing(dp(2).toFloat(), 1f) },
                fullWidth().also { it.topMargin = dp(4) }
            )
        }
        content.addView(
            label("Aucune probabilité ne garantit un résultat. Misez uniquement ce que vous pouvez perdre.", 9f, MUTED),
            fullWidth().also { it.topMargin = dp(4); it.bottomMargin = dp(8) }
        )

        if (matchId.isNotBlank() && !consensusEmpty) {
            val side = bookmakerSide(selection, imageHome, imageAway)
            addMatchCodeTicket(content, imageHome, imageAway, imageMarket, selection) { choice ->
                val body = JSONObject()
                    .put("bookmaker", choice)
                    .put("home", imageHome)
                    .put("away", imageAway)
                    .put("market", imageMarket)
                    .put("selection", selection)
                    .put("side", side)
                    .put("is_pes", (analysisMatch?.takeIf { it.optString("I") == matchId }
                        ?: findCurrentMatch(matchId))?.optBoolean("PES") == true)
                val line = imageLine?.replace(',', '.')?.toDoubleOrNull()
                if (line != null) body.put("line", line)
                val odds = imageQuote?.odds?.replace(',', '.')?.toDoubleOrNull()
                if (odds != null) body.put("book_odds", odds)
                api.post("/api/match/${android.net.Uri.encode(matchId)}/bookmaker-code", body)
            }
        }

        content.addView(
            actionButton("Voir l’analyse détaillée") { renderAnalysisScreen() },
            fullWidth().also { it.topMargin = dp(4); it.bottomMargin = dp(8) }
        )
        val pronosticActions = mutableListOf<View>()
        pronosticActions.add(menuRow(R.drawable.ic_image, "Enregistrer l’image de la prédiction", "Même carte que l’image de coupon") {
            val imageData = predictionImageData
            if (imageData != null) {
                if (matchId.isNotBlank()) imageData.put("_match_id", matchId)
                saveCouponImage(imageData, "prediction")
            } else saveCurrentContentImage("prediction")
        })
        pronosticActions.add(menuRow(R.drawable.ic_history, "Retour aux informations du match", null) { backToMatch(matchId) })
        content.addView(actionGroup(pronosticActions), fullWidth().also { it.topMargin = dp(10) })
    }

    /** Fait clignoter le pronostic principal pour qu’il soit remarqué. */
    private fun startPronosticPulse(card: LinearLayout, badge: TextView, pick: TextView) {
        pronosticPulse?.cancel()
        val stroke = GradientDrawable().apply {
            setColor(PANEL)
            cornerRadius = dp(18).toFloat()
            setStroke(dp(2), LIME)
        }
        card.background = stroke
        pronosticPulse = ValueAnimator.ofFloat(0f, 1f).apply {
            duration = 900
            repeatMode = ValueAnimator.REVERSE
            repeatCount = ValueAnimator.INFINITE
            addUpdateListener { animation ->
                val t = animation.animatedValue as Float
                pick.setTextColor(blendColor(WHITE, LIME, t))
                badge.alpha = 0.4f + 0.6f * (1f - t)
                stroke.setStroke(dp(2), blendColor(LIME, LINE, t))
            }
            start()
        }
    }

    private fun blendColor(from: Int, to: Int, t: Float): Int {
        val k = t.coerceIn(0f, 1f)
        return Color.argb(
            (Color.alpha(from) + (Color.alpha(to) - Color.alpha(from)) * k).toInt(),
            (Color.red(from) + (Color.red(to) - Color.red(from)) * k).toInt(),
            (Color.green(from) + (Color.green(to) - Color.green(from)) * k).toInt(),
            (Color.blue(from) + (Color.blue(to) - Color.blue(from)) * k).toInt()
        )
    }

    /** Analyse technique du même chargement : aucune requête, aucun crédit. */
    private fun renderAnalysisScreen() {
        val zone = analysisZone
        if (zone == null) { showAnalysisHub(); return }
        val matchId = analysisMatchId.orEmpty()
        val fallback = analysisFallback
        noteScreen("analysis-detail:$matchId") { renderAnalysisScreen() }
        updateNavActive("analysis")
        clearContent()
        sectionTitle("Analyse détaillée", "Moteurs, marchés secondaires et historique")

        zone.selectFirst(".pl-provenance")?.let { source ->
            val sourceText = source.select("span, small").joinToString("\n") { it.text() }.trim()
            if (sourceText.isNotBlank()) content.addView(messageCard("Sources et fraîcheur\n$sourceText"), fullWidth().also { it.bottomMargin = dp(10) })
        }
        zone.selectFirst(".pl-team-scores")?.let { expected ->
            // Le bloc mêle noms d’équipes et moyennes : on ne garde que les
            // valeurs numériques pour éviter un texte collé.
            val values = expected.select("span").map { it.text().trim() }
                .filter { it.replace(',', '.').toDoubleOrNull() != null }
            if (values.size >= 2) {
                val expectedCard = cardColumn()
                expectedCard.addView(label("Buts attendus · moyenne des modèles", 13f, MUTED, bold = true))
                expectedCard.addView(label("${values[0]}    —    ${values[1]}", 18f, WHITE, bold = true).withMargin(top = 6))
                content.addView(expectedCard, fullWidth().also { it.bottomMargin = dp(10) })
            }
        }

        val graphRows = zone.select(".pl-graph-row")
        if (graphRows.isNotEmpty()) {
            content.addView(label("Autres estimations des marchés", 17f, WHITE, bold = true).withMargin(top = 4, bottom = 4))
            val groups = graphRows.groupBy { row ->
                when (row.attr("data-category")) { "1x2" -> "Résultat 1X2"; "goals" -> "Buts"; "parity" -> "Pair / impair"; "score" -> "Scores exacts"; else -> "Autres marchés" }
            }
            groups.forEach { (title, rows) ->
                val group = cardColumn()
                group.addView(label(title, 15f, LIME, bold = true).withMargin(bottom = 5))
                rows.take(8).forEach { row ->
                    val line = row.selectFirst(".pl-graph-label")
                    val name = line?.selectFirst("span")?.text().orEmpty()
                    val percent = line?.selectFirst("b")?.text().orEmpty()
                    val note = row.selectFirst("small")?.text().orEmpty()
                    val item = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(10), dp(8), dp(10), dp(8)); background = softBox(9) }
                    val head = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
                    head.addView(label(name, 13f, WHITE, bold = true), LinearLayout.LayoutParams(0, -2, 1f))
                    head.addView(label(percent, 14f, LIME, bold = true))
                    item.addView(head)
                    if (note.isNotBlank()) item.addView(label(note, 10f, MUTED).withMargin(top = 3))
                    group.addView(item, fullWidth().also { it.topMargin = dp(4) })
                }
                if (rows.size > 8) group.addView(actionButton("Afficher les ${rows.size - 8} autres") {
                    AlertDialog.Builder(this).setTitle(title).setItems(rows.drop(8).map { it.selectFirst(".pl-graph-label")?.text().orEmpty() + " · " + it.selectFirst("small")?.text().orEmpty() }.toTypedArray(), null).setPositiveButton("Fermer", null).show()
                })
                content.addView(group, fullWidth().also { it.bottomMargin = dp(9) })
            }
        }

        val providers = zone.select(".pl-model")
        if (providers.isNotEmpty()) {
            content.addView(label("Détail par moteur", 17f, WHITE, bold = true).withMargin(top = 5, bottom = 5))
            providers.forEach { provider ->
                val block = cardColumn()
                val header = provider.selectFirst("header")?.text().orEmpty()
                block.addView(label(header, 14f, LIME, bold = true))
                provider.selectFirst(".pl-meta")?.text()?.takeIf(String::isNotBlank)?.let { block.addView(label(it, 11f, MUTED).withMargin(top = 4)) }
                provider.select(".pl-model-pick").forEach { pick -> block.addView(label(pick.text(), 12f, WHITE).withMargin(top = 5)) }
                content.addView(block, fullWidth().also { it.bottomMargin = dp(7) })
            }
        }

        zone.selectFirst(".pl-pitch-oracle")?.let { pitch ->
            // Le détail complet du modèle de cette ligue : distributions, lignes
            // jouables, prix réellement proposés et la preuve du backtest.
            val head = pitch.select(".po-head span").map { it.text().trim() }.filter { it.isNotBlank() }
            val cards = pitch.select(".po-card")
            val proof = pitch.selectFirst(".po-proof")?.text().orEmpty().trim()
            if (cards.isNotEmpty() || head.isNotEmpty() || proof.isNotBlank()) {
                val block = cardColumn()
                block.addView(label("Pitch Oracle · modèle entraîné sur cette ligue", 15f, LIME, bold = true))
                if (head.isNotEmpty()) block.addView(label(head.joinToString(" · "), 10f, MUTED).withMargin(top = 4))
                cards.forEach { card ->
                    val title = card.selectFirst("h5")?.text().orEmpty().trim()
                    val badge = card.selectFirst(".po-badge")?.text().orEmpty().trim()
                    if (title.isBlank()) return@forEach
                    val item = LinearLayout(this).apply {
                        orientation = LinearLayout.VERTICAL
                        setPadding(dp(10), dp(8), dp(10), dp(8))
                        background = softBox(9)
                    }
                    item.addView(label(if (badge.isBlank()) title else "$title · $badge", 12f, WHITE, bold = true))
                    card.selectFirst(".po-source")?.text()?.trim()?.takeIf(String::isNotBlank)?.let {
                        item.addView(label(it, 10f, MUTED).withMargin(top = 3))
                    }
                    card.select(".po-bar").forEach { bar ->
                        val name = bar.selectFirst("span")?.text().orEmpty().trim()
                        val value = bar.selectFirst("b")?.text().orEmpty().trim()
                        if (name.isNotBlank()) item.addView(label("$name  ·  $value", 11f, WHITE).withMargin(top = 3))
                    }
                    card.select(".po-line").take(4).forEach { line ->
                        item.addView(label(line.text().trim().replace("  ", " "), 11f, WHITE).withMargin(top = 3))
                    }
                    val caption = card.selectFirst(".po-caption")?.text().orEmpty().trim()
                    if (caption.isNotBlank()) item.addView(label(caption, 10f, MUTED).withMargin(top = 5))
                    card.select(".po-edge").forEach { edge ->
                        val gain = edge.selectFirst("em")?.text().orEmpty().trim()
                        val cells = edge.select("span, b").map { it.text().trim() }.filter { it.isNotBlank() }
                        if (cells.isEmpty()) return@forEach
                        item.addView(label((cells + gain).joinToString("  ·  "), 10f,
                            if (gain.startsWith("+")) LIME else WARN).withMargin(top = 3))
                    }
                    val scores = card.select(".po-score").take(5).joinToString("   ") { it.text().trim() }
                    if (scores.isNotBlank()) item.addView(label(scores, 11f, WHITE).withMargin(top = 3))
                    block.addView(item, fullWidth().also { it.topMargin = dp(5) })
                }
                if (proof.isNotBlank()) block.addView(label(proof, 10f, MUTED).withMargin(top = 7))
                content.addView(block, fullWidth().also { it.bottomMargin = dp(9) })
            }
        }

        zone.selectFirst(".pl-history")?.let { history ->
            val leagueLabel = history.selectFirst(".pl-history-caption")?.text().orEmpty()
            val block = cardColumn()
            block.addView(label("FORME RÉCENTE & CONTEXTE · FC MATCHDAY", 10f, LIME, bold = true))
            if (leagueLabel.isNotBlank()) block.addView(label(leagueLabel, 10f, MUTED).withMargin(top = 4))

            history.select(".pl-history-team").forEach { team ->
                val name = team.selectFirst("h5")?.text()?.trim().orEmpty()
                if (name.isBlank()) return@forEach
                block.addView(label(name, 13f, WHITE, bold = true).withMargin(top = 10))
                team.selectFirst(".pl-history-team-stats")?.text()?.trim()?.takeIf(String::isNotBlank)?.let {
                    block.addView(label(it, 10f, MUTED).withMargin(top = 3))
                }
                team.selectFirst(".pl-history-team-split")?.let { split ->
                    val parts = split.select("span").mapNotNull { it.text().trim().takeIf(String::isNotBlank) }
                    if (parts.isNotEmpty()) block.addView(label(parts.joinToString(" · "), 10f, MUTED).withMargin(top = 3))
                }
                team.selectFirst(".pl-history-team-sides")?.text()?.trim()?.takeIf(String::isNotBlank)?.let {
                    block.addView(label(it, 10f, MUTED).withMargin(top = 3))
                }
                val scored = mutableListOf<Float>()
                val conceded = mutableListOf<Float>()
                team.select(".pl-history-point").forEach { point ->
                    point.attr("data-for").replace(',', '.').toFloatOrNull()?.let(scored::add)
                    point.attr("data-against").replace(',', '.').toFloatOrNull()?.let(conceded::add)
                }
                if (scored.size >= 2 && scored.size == conceded.size) {
                    block.addView(
                        HistoryLineChartView(this, scored, conceded, HOME_SIDE, AWAY_SIDE,
                            blendColor(LINE, PANEL, 0.35f)),
                        LinearLayout.LayoutParams(-1, dp(116)).apply { topMargin = dp(3) }
                    )
                    val legend = LinearLayout(this).apply {
                        orientation = LinearLayout.HORIZONTAL
                        gravity = Gravity.CENTER
                    }
                    legend.addView(LegendLineView(this, HOME_SIDE, false), LinearLayout.LayoutParams(dp(20), dp(10)))
                    legend.addView(label("Marqués", 9f, MUTED))
                    legend.addView(LegendLineView(this, AWAY_SIDE, true), LinearLayout.LayoutParams(dp(20), dp(10)).apply { leftMargin = dp(12) })
                    legend.addView(label("Encaissés", 9f, MUTED))
                    block.addView(legend, fullWidth().also { it.topMargin = dp(2) })
                } else {
                    block.addView(label("Courbe indisponible : historique récent insuffisant dans cette ligue.", 10f, MUTED).withMargin(top = 4))
                }
                val form = team.select(".pl-history-result").joinToString("  ") { it.text().trim() }
                if (form.isNotBlank()) block.addView(label("Résultats · $form", 10f, MUTED).withMargin(top = 3))
            }

            history.select(".pl-history-comparison .pl-history-metric").forEach { metric ->
                val title = metric.selectFirst("span")?.text()?.trim().orEmpty()
                val values = metric.selectFirst("b")?.text()?.trim().orEmpty()
                if (title.isBlank()) return@forEach
                val row = LinearLayout(this).apply {
                    orientation = LinearLayout.HORIZONTAL
                    gravity = Gravity.CENTER_VERTICAL
                    addView(label(title, 10f, MUTED), LinearLayout.LayoutParams(0, -2, 1f))
                    addView(label(values, 10f, WHITE, bold = true), LinearLayout.LayoutParams(-2, -2))
                }
                block.addView(row, fullWidth().also { it.topMargin = dp(9) })
                val barRow = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
                metric.select(".pl-history-dual span").forEach { item ->
                    val percent = Regex("--bar:([0-9]+(?:\\.[0-9]+)?)%")
                        .find(item.attr("style"))?.groupValues?.getOrNull(1)?.toFloatOrNull()?.coerceIn(0f, 100f) ?: 0f
                    val color = if (item.hasClass("home")) HOME_SIDE else AWAY_SIDE
                    val rail = LinearLayout(this@MainActivity).apply {
                        orientation = LinearLayout.HORIZONTAL
                        background = roundedFill(blendColor(LINE, PANEL, 0.35f), 4)
                        clipToOutline = true
                        addView(View(this@MainActivity).apply { background = roundedFill(color, 4) },
                            LinearLayout.LayoutParams(0, dp(5), percent.coerceAtLeast(0.5f)))
                        addView(View(this@MainActivity), LinearLayout.LayoutParams(0, dp(5), (100f - percent).coerceAtLeast(0.5f)))
                    }
                    barRow.addView(rail, fullWidth().also { it.topMargin = dp(3) })
                }
                block.addView(barRow, fullWidth())
            }

            history.selectFirst(".pl-history-duels")?.text()?.trim()?.takeIf(String::isNotBlank)?.let {
                block.addView(label(it, 10f, MUTED).withMargin(top = 11))
            }
            content.addView(block, fullWidth().also { it.bottomMargin = dp(9) })
        }

        val note = zone.selectFirst(".pl-foot")?.text().orEmpty()
        if (note.isNotBlank()) content.addView(label(note, 11f, MUTED).withMargin(top = 4, bottom = 8))
        if (graphRows.isEmpty() && providers.isEmpty() && zone.select(".pl-prob").isEmpty()) content.addView(messageCard(zone.text().ifBlank { fallback }), fullWidth())

        val question = inputField().apply { hint = "Question facultative sur cette analyse"; maxLines = 3; filters = arrayOf(android.text.InputFilter.LengthFilter(600)) }
        content.addView(question, fullWidth().also { it.topMargin = dp(10); it.bottomMargin = dp(7) })
        content.addView(actionButton("Demander une explication à Patterno") {
            request("Patterno prépare son explication…", { api.post("/api/match/$matchId/patterno-explain", JSONObject().put("question", question.text.toString().trim())) }) { answer ->
                AlertDialog.Builder(this).setTitle("Explication Patterno").setMessage(answer.jsonOrNull()?.optString("explanation")?.takeIf(String::isNotBlank) ?: answer.errorMessage("Explication indisponible.")).setPositiveButton("Fermer", null).show()
            }
        }, fullWidth().also { it.bottomMargin = dp(10) })
        val analysisActions = mutableListOf<View>()
        analysisActions.add(menuRow(R.drawable.ic_layers, "Revenir au pronostic", "Verdict et marché principal") { renderPronosticScreen() })
        analysisActions.add(menuRow(R.drawable.ic_history, "Retour aux informations du match", null) { backToMatch(matchId) })
        analysisActions.add(menuRow(R.drawable.ic_calendar, "Choisir un autre match", "Repartir du flux de matchs") { showMatches(true) })
        content.addView(actionGroup(analysisActions), fullWidth())
    }

    private fun backToMatch(matchId: String) {
        val match = analysisMatch?.takeIf { it.optString("I") == matchId } ?: findCurrentMatch(matchId)
        if (match != null) showMatchDetail(match) else showMatches(true)
    }

    private fun showAnalysisHub() {
        updateNavActive("analysis")
        if (!restoringScreen && hasSession() && analysisZone != null) {
            noteScreen("analysis") { showAnalysisHub() }
            renderPronosticScreen()
            return
        }
        noteScreen("analysis") { showAnalysisHub() }
        clearContent()
        sectionTitle("Analyses", "L’étude détaillée d’un match par les moteurs")
        val intro = cardColumn()
        intro.addView(label("Votre espace analyse", 16f, WHITE, bold = true))
        intro.addView(label("Choisissez un match pour lancer son analyse. Le pronostic (verdict et marché principal) puis l’analyse détaillée (moteurs, marchés secondaires, historique) s’ouvrent ici, sans changer d’onglet.", 13f, MUTED).withMargin(top = 6))
        content.addView(intro, fullWidth().also { it.bottomMargin = dp(10) })
        tutorialAnchors["analysis.intro"] = intro
        if (!hasSession()) {
            content.addView(actionButton("Se connecter") { showLogin("Connectez-vous pour analyser un match.") }, fullWidth().also { it.bottomMargin = dp(8) })
            content.addView(secondaryButton("Parcourir les matchs") { showMatches(true) }, fullWidth())
        } else {
            content.addView(actionButton("Choisir un match à analyser") { showMatches(true) }, fullWidth())
        }
    }

    private fun showAnalysisNative(text: String, title: String, matchId: String? = null) {
        noteScreen("analysis-text:${matchId ?: title}") { showAnalysisNative(text, title, matchId) }
        if (matchId != null) {
            // Réponse sans zone structurée : elle n’est pas rejouable, on vide
            // donc la reprise pour ne pas rouvrir une ancienne analyse.
            analysisZone = null
            analysisFallback = ""
            analysisMatchId = matchId
            analysisMatch = findCurrentMatch(matchId)
            updateNavActive("analysis")
        }
        clearContent()
        sectionTitle(title, "Résultat fourni par les moteurs du serveur")
        val result = label(text, 14f, WHITE)
        result.setPadding(dp(16), dp(15), dp(16), dp(15))
        result.background = GradientDrawable().apply {
            setColor(PANEL)
            cornerRadius = dp(16).toFloat()
            setStroke(dp(1), LINE)
        }
        content.addView(result, fullWidth())
        if (matchId != null) {
            val question = inputField().apply { hint = "Question à Patterno (600 caractères max)"; maxLines = 4; filters = arrayOf(android.text.InputFilter.LengthFilter(600)) }
            content.addView(question, fullWidth().also { it.topMargin = dp(12); it.bottomMargin = dp(7) })
            content.addView(actionButton("Demander une explication à Patterno") {
                request("Patterno prépare son explication…", { api.post("/api/match/$matchId/patterno-explain", JSONObject().put("question", question.text.toString().trim())) }) { answer ->
                    val json = answer.jsonOrNull()
                    val explanation = json?.optString("explanation")?.takeIf(String::isNotBlank)
                    AlertDialog.Builder(this).setTitle("Explication Patterno").setMessage(explanation ?: answer.errorMessage("Explication indisponible. Consultez d’abord l’analyse de ce match.")).setPositiveButton("Fermer", null).show()
                }
            }, fullWidth())
        }
        content.addView(secondaryButton("Retour aux matchs") { showMatches(true) }, fullWidth().also { it.topMargin = dp(12) })
    }

    private fun toggleFollow(match: JSONObject) {
        if (!hasSession()) { showLogin("Connectez-vous pour suivre ce match."); return }
        val id = match.optString("I")
        request("Mise à jour du suivi…", { api.get("/api/matches/$id/follow") }) { current ->
            if (current.status == 401 || current.jsonOrNull() == null) {
                showLogin("Connectez-vous pour suivre ce match.")
                return@request
            }
            val followed = current.jsonOrNull()?.optBoolean("followed") == true
            if (followed) {
                request("Retrait du suivi…", { api.delete("/api/matches/$id/follow") }) { result ->
                    if (result.ok) {
                        NotificationStore(this).removeFollow(id)
                        NotificationScheduler.cancelKickoff(this, id)
                    } else {
                        Toast.makeText(this, result.errorMessage("Impossible de retirer ce match du suivi."), Toast.LENGTH_LONG).show()
                    }
                    showMatchDetail(match)
                }
            } else {
                val payload = JSONObject()
                    .put("home", match.optString("O1"))
                    .put("away", match.optString("O2"))
                    .put("league", leagueOf(match))
                    .put("kickoff_ts", match.optLong("S", 0))
                    .put("odds_snapshot", JSONArray())
                    .put("logos_snapshot", JSONObject())
                request("Ajout au suivi…", { api.post("/api/matches/$id/follow", payload) }) { result ->
                    if (result.ok && result.jsonOrNull()?.optBoolean("followed") != false) {
                        val follow = FollowedMatch(
                            matchId = id,
                            home = match.optString("O1", "Domicile"),
                            away = match.optString("O2", "Extérieur"),
                            league = leagueOf(match),
                            kickoffEpoch = match.optLong("S", 0L)
                        )
                        NotificationStore(this).upsertFollow(follow)
                        NotificationScheduler.scheduleKickoff(this, follow)
                        NotificationScheduler.scheduleImmediate(this)
                    }
                    Toast.makeText(this, result.jsonOrNull()?.optString("message") ?: if (result.ok) "Match suivi." else result.errorMessage("Impossible d’ajouter ce match au suivi."), Toast.LENGTH_SHORT).show()
                    showMatchDetail(match)
                }
            }
        }
    }

    private fun saveMatchImage(match: JSONObject) {
        // Si l’analyse de ce match a déjà été chargée, on réutilise exactement
        // les données de la prédiction pour produire la même image que le coupon.
        val existing = predictionImageData
        if (existing != null && predictionImageMatchId == match.optString("I")) {
            saveCouponImage(existing, "match")
            return
        }
        val pick = JSONObject()
            .put("home", match.optString("O1"))
            .put("away", match.optString("O2"))
            .put("league", leagueOf(match))
            .put("home_logo", feedLogoUrl(match, "O1IMG", "O1I", "logo_teams"))
            .put("away_logo", feedLogoUrl(match, "O2IMG", "O2I", "logo_teams"))
            .put("league_logo", feedLogoUrl(match, "CHIMG", "LI", "logo_leagues"))
            .put("market", "1X2")
            .put("selection", "Cotes du match")
            .put("line", "")
            .put("probability", "")
            .put("agreement", "")
            .put("book_odds", "")
            .put("fair_odds", "")
            .put("odds_1x2", odds1x2Json(match))
            .put("providers", JSONArray())
            .put("kickoff", kickoff(match.optLong("S", 0)))
        saveCouponImage(JSONObject().put("document_kind", "match").put("picks", JSONArray().put(pick)), "match")
    }

    private fun leagueOf(match: JSONObject): String = match.optString("L").ifBlank { match.optString("LE", "Football virtuel") }
    private fun sportOf(match: JSONObject): String {
        val league = leagueOf(match).lowercase(java.util.Locale.ROOT)
        return when {
            listOf("wta", "atp", "tennis").any { league.contains(it) } -> "Tennis"
            listOf("basket", "nbl", "nba", "ipbl").any { league.contains(it) } -> "Basketball"
            league.contains("hockey") -> "Hockey"
            listOf("tbl", "table").any { league.contains(it) } -> "Table Basketball"
            league.contains("cricket") -> "Cricket"
            else -> "Football"
        }
    }

    private fun matchStatus(match: JSONObject): String {
        if (match.optBoolean("SEGA")) {
            val text = feedStatusWord(match.optString("SEGASTATUS"))
            return when {
                text.contains("termine") || text.contains("fini") -> "Terminé"
                match.optBoolean("SEGALIVE", false) -> "En direct"
                else -> "À venir"
            }
        }
        val now = System.currentTimeMillis() / 1000
        val start = match.optLong("S", 0)
        val sc = match.optJSONObject("SC")
        // Même règle que le collecteur : seuls F et les libellés exacts de CPS/I
        // prouvent une fin ; « 1ère mi-temps terminée » n'est pas une fin de match.
        val cps = feedStatusWord(sc?.optString("CPS", ""))
        val inner = feedStatusWord(sc?.optString("I", ""))
        val finished = match.optBoolean("F", false) ||
            cps in FEED_FINISH_WORDS || inner in FEED_FINISH_WORDS
        // Filet pour les ligues qui omettent CPS (Rush, Penalty) : du jeu
        // documenté — un but dans SC.FS ou des périodes SC.PS — prouve le
        // coup d'envoi. Sans ça ces matchs restent figés « À venir ». Une
        // ligne qui annonce encore « Début dans … » / « Paris avant… » porte
        // éventuellement le score d'un tour précédent : jamais du direct.
        val sls = feedStatusWord(sc?.optString("SLS", ""))
        val fs = sc?.optJSONObject("FS")
        val hasScore = fs != null && fs.length() > 0
        val hasPeriods = sc?.optJSONArray("PS")?.length()?.let { it > 0 } == true
        val preStart = sls.startsWith("debut dans") || inner.contains("avant")
        val live = cps in FEED_LIVE_WORDS || ((hasScore || hasPeriods) && !preStart)
        return when {
            finished -> "Terminé"
            start > now -> "À venir"
            live -> "En direct"
            else -> "À venir"
        }
    }

    // Même règle que le collecteur VERITAS : un côté absent de SC.FS n'a pas
    // marqué, un SC.FS vide n'est un 0-0 que si les périodes (SC.PS) le
    // documentent — jamais de score inventé.
    private fun feedScoreText(match: JSONObject, status: String): String {
        if (status == "À venir") return "VS"
        val sc = match.optJSONObject("SC")
        fun number(value: Any?): Int? = when (value) {
            is Number -> value.toInt().takeIf { it in 0..99 }
            is String -> value.toIntOrNull()?.takeIf { it in 0..99 }
            else -> null
        }
        val fs = sc?.optJSONObject("FS")
        if (fs != null && (fs.has("S1") || fs.has("S2"))) {
            val home = if (fs.has("S1")) number(fs.opt("S1")) ?: return "VS" else 0
            val away = if (fs.has("S2")) number(fs.opt("S2")) ?: return "VS" else 0
            return "$home : $away"
        }
        val periods = sc?.optJSONArray("PS")
        var home = 0
        var away = 0
        var count = 0
        if (periods != null) for (index in 0 until periods.length()) {
            val value = periods.optJSONObject(index)?.optJSONObject("Value") ?: continue
            count++
            home += number(value.opt("S1")) ?: 0
            away += number(value.opt("S2")) ?: 0
        }
        if (count < (if (status == "Terminé") 2 else 1)) return "VS"
        return "$home : $away"
    }

    private fun oddsMap(match: JSONObject): LinkedHashMap<Int, String> {
        val found = LinkedHashMap<Int, String>()
        for (container in listOf("E", "AE")) {
            val odds = match.optJSONArray(container) ?: continue
            for (i in 0 until odds.length()) {
                val group = odds.optJSONObject(i) ?: continue
                collect1x2(group, group.optInt("G"), found)
                val markets = group.optJSONArray("ME") ?: continue
                for (j in 0 until markets.length()) {
                    val row = markets.optJSONObject(j) ?: continue
                    val groupId = if (row.has("G")) row.optInt("G") else group.optInt("G")
                    collect1x2(row, groupId, found)
                }
            }
        }
        return found
    }

    private fun collect1x2(row: JSONObject, groupId: Int, found: LinkedHashMap<Int, String>) {
        if (groupId != 1 || row.optInt("T") !in 1..3) return
        val odd = row.opt("C")?.toString()?.takeIf { it != "null" } ?: return
        found[row.optInt("T")] = odd
    }

    private fun odds1x2(match: JSONObject): String {
        val found = oddsMap(match)
        return listOfNotNull(found[1]?.let { "1 $it" }, found[2]?.let { "X $it" }, found[3]?.let { "2 $it" }).joinToString(" · ")
    }

    private fun odds1x2Json(match: JSONObject): JSONArray {
        val found = oddsMap(match)
        val result = JSONArray()
        listOf(1 to "1", 2 to "X", 3 to "2").forEach { (type, label) ->
            found[type]?.let { result.put(JSONObject().put("label", label).put("cote", it)) }
        }
        return result
    }

    /**
     * Retrouve la cote réelle du marché sélectionné dans le flux 888Starz.
     * Sert à alimenter la carte de l’image avec la même cote que le site.
     */
    private fun resolveBookQuote(match: JSONObject, market: String, selection: String, line: String?): BookQuote? {
        val family = market.lowercase(java.util.Locale.ROOT).substringBefore(" · ").trim()
        val selected = selection.lowercase(java.util.Locale.ROOT).trim()
        val home = match.optString("O1").lowercase(java.util.Locale.ROOT).trim()
        val away = match.optString("O2").lowercase(java.util.Locale.ROOT).trim()
        val requestedLine = line?.replace(',', '.')?.toDoubleOrNull()
        val entries = ArrayList<Pair<JSONObject, JSONObject>>()
        for (container in listOf("E", "AE")) {
            val groups = match.optJSONArray(container) ?: continue
            for (i in 0 until groups.length()) {
                val group = groups.optJSONObject(i) ?: continue
                entries.add(group to group)
                val markets = group.optJSONArray("ME") ?: continue
                for (j in 0 until markets.length()) {
                    markets.optJSONObject(j)?.let { entries.add(it to group) }
                }
            }
        }
        for ((row, parent) in entries) {
            val price = row.opt("C")?.toString()?.replace(',', '.')?.toDoubleOrNull()
                ?.takeIf { it > 1 } ?: continue
            val groupId = (if (row.has("G")) row.optInt("G") else parent.optInt("G")).takeIf { it > 0 } ?: continue
            val type = (if (row.has("T")) row.optInt("T") else parent.optInt("T")).takeIf { it > 0 } ?: continue
            val sameLine = requestedLine != null && listOf("P", "L", "line", "V").any { key ->
                row.opt(key)?.toString()?.replace(',', '.')?.toDoubleOrNull()
                    ?.let { kotlin.math.abs(it - requestedLine) < 0.001 } == true
            }
            val indicator = "G$groupId/T$type" + if (requestedLine != null) {
                "/P${if (requestedLine > 0) "+" else ""}${formatOddsNumber(requestedLine)}"
            } else ""
            val matches = when {
                (family.contains("1x2") || family.contains("1 x 2")) && groupId == 1 -> when (type) {
                    1 -> selected == home || selected == "1" || selected == "home"
                    2 -> selected.contains("nul") || selected == "x" || selected == "draw"
                    3 -> selected == away || selected == "2" || selected == "away"
                    else -> false
                }
                family.contains("total") && groupId in 17..18 && sameLine -> {
                    if (selected.contains("plus") || selected.contains("over")) type in listOf(7, 9)
                    else if (selected.contains("moins") || selected.contains("under")) type in listOf(8, 10)
                    else false
                }
                (family.contains("pair") || family.contains("parity")) && groupId in 74..75 -> {
                    if (selected.contains("pair") || selected.contains("even")) type in listOf(1, 4, 180)
                    else if (selected.contains("impair") || selected.contains("odd")) type in listOf(2, 5, 181)
                    else false
                }
                (family.contains("marquent") || family.contains("btts")) && groupId in 19..20 -> {
                    if (selected.contains("oui") || selected.contains("yes")) type in listOf(1, 180)
                    else if (selected.contains("non") || selected.contains("no")) type in listOf(2, 181)
                    else false
                }
                family.contains("double chance") && groupId in 3..8 -> when {
                    selected.contains("1x") -> type == 4
                    selected.contains("12") -> type == 5
                    selected.contains("x2") -> type == 6
                    else -> false
                }
                else -> false
            }
            if (matches) return BookQuote(formatOddsNumber(price), indicator)
        }
        return null
    }

    private fun formatOddsNumber(value: Double): String =
        String.format(java.util.Locale.US, "%.3f", value).trimEnd('0').trimEnd('.')

    private fun findCurrentMatch(matchId: String): JSONObject? {
        for (i in 0 until currentMatches.length()) {
            val match = currentMatches.optJSONObject(i) ?: continue
            if (match.optString("I") == matchId) return match
        }
        return null
    }

    /**
     * Rechargement des prédictions : offres lisibles, choix explicite puis
     * discussion WhatsApp avec l’administrateur. Affiché quand un compte n’a
     * plus de crédit ni d’essai, et depuis le profil.
     */
    private fun showOffers(origin: String = "profile", matchId: String? = null) {
        if (!hasSession()) {
            showLogin("Connectez-vous pour recharger vos prédictions.")
            return
        }
        updateNavActive(when (origin) { "coupon" -> "coupon"; "analysis" -> "analysis"; else -> "profile" })
        noteScreen("offers:$origin") { showOffers(origin, matchId) }
        clearContent()
        sectionTitle("Plus de prédictions", "Choisissez une offre, puis validez sur WhatsApp")

        val intro = cardColumn()
        intro.addView(label("RECHARGE", 11f, LIME, bold = true))
        intro.addView(label(
            when (origin) {
                "analysis" -> "Votre essai est utilisé et votre solde est vide."
                "coupon" -> "Aucun crédit restant pour générer un coupon."
                else -> "Ajoutez des prédictions à votre compte."
            }, 17f, WHITE, bold = true
        ).withMargin(top = 6))
        intro.addView(label("Choisissez un forfait ci-dessous : WhatsApp s’ouvre avec votre demande déjà rédigée. L’administrateur crédite votre compte dès que le paiement est confirmé.", 13f, MUTED).withMargin(top = 6))
        content.addView(intro, fullWidth().also { it.bottomMargin = dp(14) })

        val plansHost = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        content.addView(plansHost, fullWidth())
        plansHost.addView(messageCard("Chargement des offres…"), fullWidth())

        var plans = JSONArray()
        var selected = 0
        var refreshPlans: () -> Unit = {}
        val cta = actionButton("Chargement des offres…") {}
        cta.isEnabled = false

        fun offerCredits(plan: JSONObject): Int = plan.optInt("credits", 0)
        fun offerPrice(plan: JSONObject): Int = plan.optInt("price_fcfa", 0)
        // Arrondi, pas troncature : une division entière annoncerait 166 FCFA
        // là où le prix unitaire réel est de 167.
        fun offerUnitPrice(plan: JSONObject): Int =
            Math.round(offerPrice(plan).toDouble() / offerCredits(plan)).toInt()

        fun planCard(index: Int, plan: JSONObject): View {
            val credits = offerCredits(plan)
            val price = offerPrice(plan)
            val chosen = index == selected
            val title = if (credits > 0) "$credits PRÉDICTIONS" else "OFFRE PERSONNALISÉE"
            val detail = if (credits > 0) "${price} FCFA · ${offerUnitPrice(plan)} FCFA la prédiction"
            else "Volume et tarif à convenir avec l’administrateur"
            val card = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                setPadding(dp(16), dp(15), dp(16), dp(15))
                background = GradientDrawable().apply {
                    setColor(if (chosen) SOFT_PURPLE else PANEL)
                    cornerRadius = dp(16).toFloat()
                    setStroke(dp(if (chosen) 2 else 1), if (chosen) LIME else LINE)
                }
                isClickable = true
                isFocusable = true
                contentDescription = "$title, $detail"
                setOnClickListener {
                    if (selected != index) { selected = index; refreshPlans() }
                }
            }
            val texts = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
            texts.addView(label(title, 16f, if (chosen) ACCENT_DARK else WHITE, bold = true))
            texts.addView(label(detail, 12f, MUTED).withMargin(top = 4))
            card.addView(texts, LinearLayout.LayoutParams(0, -2, 1f))
            val mark = TextView(this).apply {
                text = if (chosen) "✓" else ""
                textSize = 14f
                gravity = Gravity.CENTER
                setTextColor(palette.background)
                background = GradientDrawable().apply {
                    shape = GradientDrawable.OVAL
                    if (chosen) setColor(ACCENT_DARK) else setStroke(dp(2), LINE)
                }
            }
            card.addView(mark, LinearLayout.LayoutParams(dp(26), dp(26)).apply { leftMargin = dp(12) })
            return card
        }

        refreshPlans = {
            plansHost.removeAllViews()
            for (i in 0 until plans.length()) {
                val plan = plans.optJSONObject(i) ?: continue
                plansHost.addView(planCard(i, plan), fullWidth().also { it.bottomMargin = dp(10) })
            }
            val plan = plans.optJSONObject(selected)
            cta.text = when {
                plan == null -> "Continuer sur WhatsApp"
                offerCredits(plan) > 0 -> "Continuer sur WhatsApp · ${offerPrice(plan)} FCFA"
                else -> "Discuter de mon offre sur WhatsApp"
            }
            cta.isEnabled = plan != null
            cta.setOnClickListener {
                val url = plans.optJSONObject(selected)?.optString("whatsapp_url").orEmpty()
                if (url.isNotBlank()) openExternalLink(url)
            }
        }

        content.addView(cta, fullWidth().also { it.topMargin = dp(4) })
        content.addView(label("Le paiement se règle directement avec l’administrateur sur WhatsApp. Vos crédits sont ajoutés à votre compte après sa confirmation.", 12f, MUTED).withMargin(top = 10))
        content.addView(secondaryButton(
            when (origin) { "analysis" -> "Retour au match"; "coupon" -> "Retour au générateur"; else -> "Retour au profil" }
        ) {
            when (origin) {
                "analysis" -> if (!matchId.isNullOrBlank()) backToMatch(matchId) else showMatches(true)
                "coupon" -> showCouponForm()
                else -> showMore()
            }
        }, fullWidth().also { it.topMargin = dp(8) })

        fun localOffers(): JSONArray {
            // Repli hors ligne : mêmes tarifs que /subscription, même numéro par défaut.
            val number = "2250100150593"
            fun plan(credits: Int?, price: Int?, text: String) = JSONObject()
                .put("credits", credits ?: JSONObject.NULL)
                .put("price_fcfa", price ?: JSONObject.NULL)
                .put("whatsapp_url", "https://wa.me/$number?text=${Uri.encode(text)}")
            return JSONArray().apply {
                put(plan(10, 750, "Bonjour, je souhaite acheter 10 prédictions pour 750 FCFA."))
                put(plan(20, 1500, "Bonjour, je souhaite acheter 20 prédictions pour 1500 FCFA."))
                put(plan(null, null, "Bonjour, je souhaite discuter d'une offre personnalisée de prédictions."))
            }
        }

        request("Chargement des offres…", { api.get("/api/app/config") }) { result ->
            val serverPlans = result.jsonOrNull()?.optJSONObject("config")
                ?.optJSONObject("prediction_offers")?.optJSONArray("offers")
            plans = serverPlans?.takeIf { it.length() > 0 } ?: localOffers()
            if (selected >= plans.length()) selected = 0
            refreshPlans()
        }
    }

    private fun openExternalLink(url: String) {
        runCatching { startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url))) }
            .onFailure { Toast.makeText(this, "Aucune application ne peut ouvrir ce lien.", Toast.LENGTH_LONG).show() }
    }

    private fun showCouponForm() {
        updateNavActive("coupon")
        noteScreen("coupon") { showCouponForm() }
        clearContent()
        sectionTitle("Pronostics", "Générez un coupon d’analyses proposé par les moteurs")
        val loggedIn = hasSession()
        var availableCredits: Int? = null
        var trialAvailable = false
        var generateButton: Button? = null
        val balanceLabel = label(
            when {
                !loggedIn -> "Connectez-vous pour voir vos crédits et générer un coupon."
                isAdminAccount -> "Compte administrateur · génération sans débit."
                else -> "Chargement de votre solde de prédictions…"
            },
            12f,
            if (loggedIn) LIME else MUTED,
            bold = true
        )
        val balanceCard = cardColumn().apply { addView(balanceLabel) }
        content.addView(balanceCard, fullWidth().also { it.bottomMargin = dp(10) })
        tutorialAnchors["coupon.balance"] = balanceCard
        // Un coupon appartient à un seul monde, comme sur l'accueil : le réel
        // passe par CALIBRE, le virtuel garde son moteur préféré en mémoire.
        var couponWorld = lastCouponSettings.optString("world", feedWorld)
        if (couponWorld !in listOf("real", "fifa", "pes", "sega")) couponWorld = "real"
        var couponVirtualEngine = lastCouponSettings.optString("virtual_engine").let {
            if (it in listOf("old", "auto", "oracxpred", "master", "pitch", "solana")) it else "auto"
        }
        val worldRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(dp(4), dp(4), dp(4), dp(4))
            background = softBox(999)
        }
        content.addView(worldRow, fullWidth().also { it.bottomMargin = dp(10) })
        if (loggedIn) request("Vérification du solde…", {
            // /api/account/summary expose aussi l'essai gratuit, indispensable
            // pour distinguer un compte autorisé d'un compte sans accès.
            val jsonResult = accountSummary() ?: api.get("/api/account/summary")
            val json = jsonResult.jsonOrNull()
            val credits = json?.optJSONObject("credits")
            when {
                jsonResult.ok && json?.optBoolean("success") == true && credits != null -> ApiResult(
                    true, jsonResult.status, JSONObject()
                        .put("available", credits.optInt("available", 0))
                        .put("trial", credits.optBoolean("trial_available"))
                        .toString()
                )
                jsonResult.status == 401 -> jsonResult
                else -> {
                    // Repli JSON pour les serveurs qui n'ont pas encore summary.
                    val fallback = api.get("/api/account/credits")
                    val fallbackJson = fallback.jsonOrNull()
                    if (fallback.ok && fallbackJson?.optBoolean("success") == true && fallbackJson.has("available")) {
                        ApiResult(true, fallback.status, JSONObject()
                            .put("available", fallbackJson.optInt("available", 0))
                            .put("trial", false)
                            .toString())
                    } else api.get("/subscription")
                }
            }
        }) { result ->
            val payload = result.jsonOrNull()
            if (payload?.has("available") == true) {
                availableCredits = payload.optInt("available", 0)
                trialAvailable = payload.optBoolean("trial", false)
                val balance = availableCredits ?: 0
                val noAccess = !isAdminAccount && balance <= 0 && !trialAvailable
                balanceLabel.text = when {
                    isAdminAccount -> "Compte administrateur · générations illimitées."
                    trialAvailable -> TRIAL_BALANCE_LABEL
                    noAccess -> "Aucun crédit disponible · rechargez pour générer un coupon"
                    else -> "$balance prédiction${if (balance > 1) "s" else ""} disponible${if (balance > 1) "s" else ""}"
                }
                balanceLabel.setTextColor(if (noAccess) WARN else LIME)
                if (noAccess) generateButton?.text = "Recharger mes prédictions"
            } else if (result.status == 401) {
                balanceLabel.text = "Connexion requise pour générer un coupon."
                balanceLabel.setTextColor(WARN)
            } else {
                val htmlBalance = if (result.ok) {
                    org.jsoup.Jsoup.parse(result.body).selectFirst(".balance")?.text()?.trim()
                } else null
                balanceLabel.text = when {
                    isAdminAccount -> "Compte administrateur · générations illimitées."
                    !htmlBalance.isNullOrBlank() -> htmlBalance
                    else -> "Solde indisponible · ${result.errorMessage("vérifiez la connexion au compte.")}"
                }
                balanceLabel.setTextColor(WARN)
            }
        }
        val form = cardColumn()
        val leagueGroup = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        leagueGroup.addView(fieldLabel("Famille de ligues"))
        val leagueFamilies = listOf("Toutes" to "Toutes", "Penalty" to "Penalty", "Highscore" to "Highscore", "Rush" to "Rush", "Classic" to "Classic")
        val leagueFamily = spinner(leagueFamilies.map { it.first }, "Famille de ligues")
        leagueFamily.setSelection(leagueFamilies.indexOfFirst { it.second == lastCouponSettings.optString("league", "Toutes") }.coerceAtLeast(0))
        leagueGroup.addView(leagueFamily, fullWidth())
        leagueGroup.addView(label("Toutes inclut chaque ligue; les autres choix limitent le générateur à cette famille.", 10f, MUTED).withMargin(top = 4))
        form.addView(leagueGroup)
        // Coupon réel : les ligues cochées restreignent le vivier des 24 h
        // avant la répartition de la journée. Aucune coche = tout le flux.
        val savedLeagues = lastCouponSettings.optJSONArray("leagues")
        val couponRealLeagues = linkedSetOf<String>().apply {
            if (savedLeagues != null) {
                for (i in 0 until savedLeagues.length()) {
                    savedLeagues.optString(i).trim().takeIf { it.isNotEmpty() }?.let { add(it) }
                }
            }
        }
        // La dernière liste reçue est gardée pour ouvrir la feuille sans attente ;
        // elle est rafraîchie à la première ouverture de chaque formulaire.
        val leaguePrefs = getSharedPreferences("coupon_leagues", MODE_PRIVATE)
        fun cachedRealLeagues(): List<Pair<String, Int>> = try {
            val raw = leaguePrefs.getString("list", null)
            if (raw.isNullOrBlank()) {
                emptyList()
            } else {
                val arr = JSONArray(raw)
                val rows = mutableListOf<Pair<String, Int>>()
                for (i in 0 until arr.length()) {
                    val row = arr.optJSONObject(i) ?: continue
                    val name = row.optString("league").trim()
                    if (name.isNotEmpty()) rows.add(name to row.optInt("matches", 0))
                }
                rows
            }
        } catch (e: Exception) {
            emptyList()
        }
        var realLeagueOptions: List<Pair<String, Int>> = cachedRealLeagues()
        var realLeagueLoading = false
        var realLeaguesFresh = false
        if (realLeagueOptions.isNotEmpty()) {
            couponRealLeagues.retainAll(realLeagueOptions.map { it.first }.toSet())
        }
        val realLeagueSummary = label("Toutes les ligues", 14f, ACCENT_DARK, bold = true)
        fun realLeagueSummaryText(): String {
            if (couponRealLeagues.isEmpty()) return "Toutes les ligues"
            val total = realLeagueOptions.filter { it.first in couponRealLeagues }.sumOf { it.second }
            val count = couponRealLeagues.size
            return "$count ligue${if (count > 1) "s" else ""} · $total match${if (total != 1) "s" else ""} sur 24 h"
        }
        fun refreshRealLeagueSummary() {
            realLeagueSummary.text = realLeagueSummaryText()
        }
        val realLeagueRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(14), 0, dp(12), 0)
            minimumHeight = dp(52)
            isClickable = true
            isFocusable = true
            background = softBox(13)
            tactile(0.98f)
            contentDescription = "Choisir les ligues du coupon réel"
        }
        realLeagueRow.addView(iconView(R.drawable.ic_trophy, 18, ACCENT_DARK), LinearLayout.LayoutParams(dp(18), dp(18)))
        realLeagueRow.addView(realLeagueSummary, LinearLayout.LayoutParams(0, -2, 1f).apply { leftMargin = dp(9) })
        realLeagueRow.addView(
            iconView(R.drawable.ic_chevron, 16, MUTED).apply { rotation = 90f },
            LinearLayout.LayoutParams(dp(16), dp(16)).apply { leftMargin = dp(6) }
        )
        fun openRealLeagueSheet() {
            val dialog = SheetDialog()
            val sheet = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                setPadding(dp(18), dp(10), dp(18), dp(14))
                background = GradientDrawable().apply {
                    setColor(PANEL)
                    val radius = dp(26).toFloat()
                    cornerRadii = floatArrayOf(radius, radius, radius, radius, 0f, 0f, 0f, 0f)
                }
            }
            dialog.sheetView = sheet
            sheet.addView(View(this).apply { background = pillBackground(LINE) }, LinearLayout.LayoutParams(dp(44), dp(4)).apply {
                gravity = Gravity.CENTER_HORIZONTAL
                bottomMargin = dp(12)
            })
            val heading = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
            heading.addView(label("Ligues du coupon", 19f, WHITE, bold = true), LinearLayout.LayoutParams(0, -2, 1f))
            heading.addView(label("Fermer", 12f, MUTED, bold = true).apply {
                setPadding(dp(12), dp(8), 0, dp(8))
                isClickable = true
                isFocusable = true
                contentDescription = "Fermer sans changer les ligues"
                setOnClickListener { dialog.dismiss() }
            }, LinearLayout.LayoutParams(-2, -2))
            sheet.addView(heading)
            sheet.addView(label("Seuls les matchs de ces ligues peuvent entrer dans le coupon des 24 h. Aucune coche garde tout le flux.", 11f, MUTED).withMargin(top = 3, bottom = 8))

            val draft = couponRealLeagues.toMutableSet()
            val summary = label("", 11f, MUTED)
            fun draftSummary() {
                summary.text = if (draft.isEmpty()) {
                    "Toutes les ligues"
                } else {
                    val total = realLeagueOptions.filter { it.first in draft }.sumOf { it.second }
                    "${draft.size} ligue${if (draft.size > 1) "s" else ""} · $total match${if (total != 1) "s" else ""} disponibles"
                }
            }
            val rowsHost = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
            var query = ""
            val search = EditText(this).apply {
                hint = "Rechercher une ligue"
                textSize = 13f
                setTextColor(WHITE)
                setHintTextColor(INPUT_HINT)
                maxLines = 1
                background = softBox(12)
                setPadding(dp(12), dp(9), dp(12), dp(9))
                imeOptions = android.view.inputmethod.EditorInfo.IME_ACTION_DONE
                contentDescription = "Rechercher une ligue"
            }
            fun rebuildRows() {
                rowsHost.removeAllViews()
                rowsHost.addView(leagueRow("Toutes les ligues", null, draft.isEmpty(), R.drawable.ic_layers) {
                    draft.clear()
                    rebuildRows()
                    draftSummary()
                }.apply { tag = null }, fullWidth())
                if (realLeagueOptions.isEmpty()) {
                    val note = when {
                        realLeagueLoading -> "Chargement des ligues…"
                        realLeaguesFresh -> "Aucune ligue n’a de match dans les 24 prochaines heures."
                        else -> "Liste indisponible pour le moment."
                    }
                    rowsHost.addView(label(note, 13f, MUTED).apply {
                        setPadding(dp(10), dp(16), dp(10), dp(16))
                    }, fullWidth())
                } else {
                    realLeagueOptions.forEach { (league, total) ->
                        val selected = league in draft
                        val row = leagueRow("$league · $total match${if (total > 1) "s" else ""}", null, selected, R.drawable.ic_trophy) {
                            if (selected) draft.remove(league) else draft.add(league)
                            rebuildRows()
                            draftSummary()
                        }
                        row.visibility = if (query.isBlank() || league.contains(query, ignoreCase = true)) View.VISIBLE else View.GONE
                        rowsHost.addView(row, fullWidth())
                    }
                }
                draftSummary()
            }
            search.addTextChangedListener(object : android.text.TextWatcher {
                override fun afterTextChanged(s: android.text.Editable?) {
                    query = s?.toString()?.trim().orEmpty()
                    for (i in 0 until rowsHost.childCount) {
                        val row = rowsHost.getChildAt(i)
                        val name = row.tag as? String
                        row.visibility = if (name == null || query.isBlank() || name.contains(query, ignoreCase = true)) {
                            View.VISIBLE
                        } else {
                            View.GONE
                        }
                    }
                }
                override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) = Unit
                override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) = Unit
            })
            rebuildRows()
            sheet.addView(search, fullWidth())
            val scroll = ScrollView(this).apply {
                clipToPadding = false
                addView(rowsHost, LinearLayout.LayoutParams(-1, -2))
            }
            sheet.addView(scroll, LinearLayout.LayoutParams(-1, 0, 1f).apply { topMargin = dp(6) })
            sheet.addView(summary, fullWidth().also { it.topMargin = dp(6) })
            val footer = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
            footer.addView(secondaryButton("Toutes les ligues") {
                couponRealLeagues.clear()
                refreshRealLeagueSummary()
                dialog.dismiss()
            }, LinearLayout.LayoutParams(0, dp(50), 1f))
            footer.addView(actionButton("Valider ces ligues") {
                couponRealLeagues.clear()
                couponRealLeagues.addAll(draft)
                refreshRealLeagueSummary()
                dialog.dismiss()
            }, LinearLayout.LayoutParams(0, dp(50), 1.6f).apply { leftMargin = dp(8) })
            sheet.addView(footer, fullWidth().also { it.topMargin = dp(12) })
            fun loadRealLeaguesInBackground() {
                if (realLeaguesFresh || realLeagueLoading) return
                realLeagueLoading = true
                rebuildRows()
                executor.execute {
                    val result = runCatching { api.get("/api/real/leagues") }.getOrNull()
                    val json = result?.takeIf { it.ok }?.jsonOrNull()
                    val fetched = json?.optBoolean("Success") == true
                    val rows = mutableListOf<Pair<String, Int>>()
                    if (fetched) {
                        val value = json?.optJSONArray("Value") ?: JSONArray()
                        for (i in 0 until value.length()) {
                            val row = value.optJSONObject(i) ?: continue
                            val league = row.optString("league").trim()
                            if (league.isNotEmpty()) rows.add(league to row.optInt("matches", 0))
                        }
                    }
                    mainHandler.post {
                        realLeagueLoading = false
                        if (fetched) {
                            realLeaguesFresh = true
                            realLeagueOptions = rows
                            if (rows.isNotEmpty()) {
                                // Une ligue absente du flux ne reste pas cochée : elle
                                // viderait le coupon sans que l'écran dise pourquoi.
                                couponRealLeagues.retainAll(rows.map { it.first }.toSet())
                                val stored = JSONArray()
                                rows.forEach { stored.put(JSONObject().put("league", it.first).put("matches", it.second)) }
                                leaguePrefs.edit().putString("list", stored.toString()).apply()
                            }
                            refreshRealLeagueSummary()
                        } else if (realLeagueOptions.isEmpty() && dialog.isShowing) {
                            Toast.makeText(this, "Ligues indisponibles pour le moment. Le coupon reste sur toutes les ligues.", Toast.LENGTH_LONG).show()
                        }
                        if (dialog.isShowing) rebuildRows()
                    }
                }
            }
            dialog.setContentView(sheet)
            dialog.show()
            loadRealLeaguesInBackground()
        }
        realLeagueRow.setOnClickListener { openRealLeagueSheet() }
        val realLeagueGroup = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        realLeagueGroup.addView(fieldLabel("Ligues"))
        realLeagueGroup.addView(realLeagueRow, fullWidth())
        realLeagueGroup.addView(label("Les ligues cochées limitent le coupon à leurs matchs des 24 prochaines heures. S’il n’y en a pas assez, le coupon aura moins de jambes.", 10f, MUTED).withMargin(top = 4))
        form.addView(realLeagueGroup)
        val marketLabel = fieldLabel("Marché")
        form.addView(marketLabel)
        // 888starz ne publie Pair / Impair et Score exact que dans le flux PES.
        // Les proposer ailleurs faisait retenir un match impossible à convertir
        // en code : ces deux choix restent donc réservés au monde PES.
        val modelOnlyMarkets = setOf("Pair / Impair", "Score exact")
        val allMarketChoices = listOf("Jouables ≥1.50", "Auto", "1X2", "Over / Under", "Pair / Impair", "Score exact",
            "Double chance", "Total individuel domicile", "Total individuel extérieur", "Les deux marquent", "Handicap")
        val allAutoChoices = listOf("Automatique (meilleure valeur)", "Vainqueur 1X2", "Double chance", "Total de buts", "Total individuel domicile", "Total individuel extérieur", "Pair / Impair", "Les deux marquent", "Handicap", "Score exact")
        fun marketChoices(world: String): List<String> =
            if (world == "pes" || world == "sega") allMarketChoices else allMarketChoices.filterNot { it in modelOnlyMarkets }
        fun autoChoices(world: String): List<String> =
            if (world == "pes" || world == "sega") allAutoChoices else allAutoChoices.filterNot { it in modelOnlyMarkets }
        val market = spinner(marketChoices(couponWorld), "Marché du coupon")
        val savedMarket = lastCouponSettings.optString("market")
        market.setSelection(marketChoices(couponWorld).indexOf(savedMarket).takeIf { it >= 0 } ?: 0)
        form.addView(market, fullWidth())
        val marketHelp = label("Cote réelle 888starz exigée pour que la jambe puisse devenir un code bookmaker.", 10f, MUTED).withMargin(top = 4)
        form.addView(marketHelp)
        val autoGroup = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        autoGroup.addView(fieldLabel("Marché automatique"))
        val auto = spinner(autoChoices(couponWorld), "Marché automatique")
        val savedAuto = lastCouponSettings.optString("auto_type")
        auto.setSelection(autoChoices(couponWorld).indexOf(savedAuto).takeIf { it >= 0 } ?: 0)
        autoGroup.addView(auto, fullWidth())
        autoGroup.addView(label("Ce sous-choix ne s’applique que lorsque le marché Auto est sélectionné.", 10f, MUTED).withMargin(top = 4))
        form.addView(autoGroup)
        fun updateMarketControls() {
            val isAuto = market.selectedItem?.toString() == "Auto"
            autoGroup.visibility = if (isAuto && couponWorld != "sega") View.VISIBLE else View.GONE
            marketHelp.text = when {
                couponWorld == "sega" -> "SEGA : le modèle Sega choisit la sélection la plus probable parmi les marchés cochés, payée à la cote du flux."
                couponWorld == "pes" -> "PES : chaque match ne cote qu’une partie de ces marchés. La jambe retenue est la sélection la plus probable selon le moteur Solana PES, payée à la cote du flux ; les matchs que le moteur ne couvre pas sont écartés."
                isAuto -> "Auto utilise le sous-choix ci-dessous. Pair / Impair et Score exact sont réservés au PES : 888starz ne les publie pas ailleurs."
                else -> "Cote réelle 888starz exigée. Pair / Impair et Score exact ne sont proposés que pour le PES, afin que chaque match retenu puisse produire un code bookmaker."
            }
        }
        market.onItemSelectedListener = object : android.widget.AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: android.widget.AdapterView<*>?, view: View?, position: Int, id: Long) = updateMarketControls()
            override fun onNothingSelected(parent: android.widget.AdapterView<*>?) = Unit
        }
        updateMarketControls()
        val engineLabel = fieldLabel("Moteur")
        form.addView(engineLabel)
        val realEngines = listOf("CALIBRE ⚽ · football réel · 9 marchés · cotes du flux" to "calibre")
        val fifaEngines = listOf(
            "Rapide ⚡ · FIFA virtuel · APIs en parallèle" to "old",
            "Auto 🧭 · meilleur moteur virtuel par match" to "auto",
            "Précis 🎯 · ORACXPRED + MASTER" to "oracxpred",
            "Ultra-rapide 🚀 · consensus maître" to "master",
            "Pitch Oracle 📊 · modèle par ligue + backtest" to "pitch",
            "Solana 1X 🧠 · probabilités mesurées · cotes du flux" to "solana"
        )
        val engineRealNote = label(realEngines[0].first, 13f, REAL_INK, bold = true).apply {
            setPadding(dp(12), dp(12), dp(12), dp(12))
            background = roundedFill(REAL_ACCENT, 12)
        }
        val enginePesNote = label("Solana PES 🎯 · PES virtuel · probabilité du moteur + cote du flux", 13f, PES_INK, bold = true).apply {
            setPadding(dp(12), dp(12), dp(12), dp(12))
            background = roundedFill(PES_ACCENT, 12)
        }
        val engineSegaNote = label("SEGA Football ⚽ · flux 1xBet + oracle Sega · probabilité du modèle + cote du flux", 13f, SEGA_INK, bold = true).apply {
            setPadding(dp(12), dp(12), dp(12), dp(12))
            background = roundedFill(SEGA_ACCENT, 12)
        }
        val engineFifa = spinner(fifaEngines.map { it.first }, "Moteur de prédiction")
        engineFifa.setSelection(
            fifaEngines.indexOfFirst { it.second == couponVirtualEngine }.coerceAtLeast(0))
        form.addView(engineRealNote, fullWidth())
        form.addView(enginePesNote, fullWidth())
        form.addView(engineSegaNote, fullWidth())
        form.addView(engineFifa, fullWidth())
        val engineHelp = label("", 10f, MUTED).withMargin(top = 4)
        form.addView(engineHelp)
        val segaMarketsGroup = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        segaMarketsGroup.addView(fieldLabel("Marchés voulus"))
        val segaGroupChecks = LinkedHashMap<Int, CheckBox>()
        val segaChecksRow = FlowRow(this)
        for ((groupId, groupName) in SegaEngine.MARKET_NAMES) {
            val box = CheckBox(this).apply {
                text = groupName
                textSize = 11f
                setTextColor(WHITE)
                isAllCaps = false
                buttonTintList = android.content.res.ColorStateList(
                    arrayOf(intArrayOf(-android.R.attr.state_checked), intArrayOf(android.R.attr.state_checked)),
                    intArrayOf(MUTED, SEGA_ACCENT)
                )
                setPadding(0, 0, dp(4), 0)
            }
            segaGroupChecks[groupId] = box
            segaChecksRow.addView(box, android.view.ViewGroup.MarginLayoutParams(
                android.view.ViewGroup.LayoutParams.WRAP_CONTENT,
                android.view.ViewGroup.LayoutParams.WRAP_CONTENT
            ).apply { rightMargin = dp(10) })
        }
        segaMarketsGroup.addView(segaChecksRow, fullWidth())
        segaMarketsGroup.addView(label("Aucun marché coché = tous les marchés. Le modèle choisit la sélection la plus probable par match.", 10f, MUTED).withMargin(top = 4))
        form.addView(segaMarketsGroup)
        fun engineHelpText(key: String): String = when (key) {
            "calibre" -> "La ligue et les données du match sont vérifiées automatiquement; si les équipes ne sont pas sûres, le match est écarté. Chaque jambe porte la cote réellement proposée par le flux."
            "auto" -> "Auto · choisit le meilleur moteur pour chaque match : Pitch Oracle d’abord s’il prouve sa fiabilité sur ce marché, puis le consensus précis, puis le moteur rapide. Un seul moteur par jambe, et le coupon indique lequel."
            "oracxpred" -> "Mode précis ORACXPRED · moteur complet (Patterno, sources concordantes) puis consensus MASTER."
            "master" -> "Mode ultra-rapide MASTER · consensus du moteur maître, sans détour par les autres modules."
            "pitch" -> "Pitch Oracle · un modèle entraîné sur cette ligue seule. Une jambe n’est proposée que si le backtest du modèle bat la référence, sinon le moteur rapide complète."
            "solana" -> "Solana 1X · probabilités recalculées match par match, avec une précision mesurée par ligue. Les compétitions Penalty sont écartées, et chaque jambe porte la cote réelle du flux."
            "pes" -> "Solana PES · probabilités calibrées sur 192 111 matchs, appariées par identifiant ; chaque jambe est la sélection la plus probable du marché choisi, à la cote du flux. Le niveau de risque filtre quand le marché le permet, sinon le seuil réellement appliqué est annoncé. Les matchs non couverts par le modèle sont écartés."
            "sega" -> "SEGA Football · flux 1xBet cyber et oracle Sega. Les analyses et coupons suivent les mêmes crédits et confirmations que FIFA et PES."
            else -> "Mode rapide · interroge les APIs de prédiction en parallèle."
        }
        engineFifa.onItemSelectedListener = object : android.widget.AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: android.widget.AdapterView<*>?, view: View?, position: Int, id: Long) {
                couponVirtualEngine = fifaEngines[position.coerceIn(0, fifaEngines.lastIndex)].second
                if (couponWorld == "fifa") engineHelp.text = engineHelpText(couponVirtualEngine)
            }
            override fun onNothingSelected(parent: android.widget.AdapterView<*>?) = Unit
        }
        fun currentEngineKey(): String = when (couponWorld) {
            "real" -> "calibre"
            "pes" -> "pes"
            "sega" -> "sega"
            else -> fifaEngines[engineFifa.selectedItemPosition.coerceIn(0, fifaEngines.lastIndex)].second
        }
        fun renderCouponWorld() {
            worldRow.removeAllViews()
            worldRow.addView(
                worldChip("Réel", "real", REAL_ACCENT, REAL_INK, couponWorld) {
                    if (couponWorld != "real") {
                        couponWorld = "real"
                        renderCouponWorld()
                    }
                }, LinearLayout.LayoutParams(0, -2, 1f))
            worldRow.addView(
                worldChip("FIFA", "fifa", VIRTUAL_ACCENT, VIRTUAL_INK, couponWorld) {
                    if (couponWorld != "fifa") {
                        couponWorld = "fifa"
                        renderCouponWorld()
                    }
                }, LinearLayout.LayoutParams(0, -2, 1f).apply { leftMargin = dp(4) })
            worldRow.addView(
                worldChip("PES", "pes", PES_ACCENT, PES_INK, couponWorld) {
                    if (couponWorld != "pes") {
                        couponWorld = "pes"
                        renderCouponWorld()
                    }
                }, LinearLayout.LayoutParams(0, -2, 1f).apply { leftMargin = dp(4) })
            worldRow.addView(
                worldChip("SEGA", "sega", SEGA_ACCENT, SEGA_INK, couponWorld) {
                    if (couponWorld != "sega") {
                        couponWorld = "sega"
                        renderCouponWorld()
                    }
                }, LinearLayout.LayoutParams(0, -2, 1f).apply { leftMargin = dp(4) })
            val real = couponWorld == "real"
            val fifa = couponWorld == "fifa"
            val pes = couponWorld == "pes"
            val sega = couponWorld == "sega"
            leagueGroup.visibility = if (fifa) View.VISIBLE else View.GONE
            realLeagueGroup.visibility = if (real) View.VISIBLE else View.GONE
            marketLabel.visibility = if (sega) View.GONE else View.VISIBLE
            market.visibility = if (sega) View.GONE else View.VISIBLE
            marketHelp.visibility = if (sega) View.GONE else View.VISIBLE
            engineLabel.visibility = if (sega) View.GONE else View.VISIBLE
            engineRealNote.visibility = if (real) View.VISIBLE else View.GONE
            enginePesNote.visibility = if (pes) View.VISIBLE else View.GONE
            engineSegaNote.visibility = if (sega) View.VISIBLE else View.GONE
            engineFifa.visibility = if (fifa) View.VISIBLE else View.GONE
            segaMarketsGroup.visibility = if (sega) View.VISIBLE else View.GONE
            engineHelp.visibility = if (pes) View.GONE else View.VISIBLE
            engineHelp.text = engineHelpText(currentEngineKey())
            if (sega) {
                balanceLabel.text = "SEGA Football · les crédits et la confirmation sont appliqués comme pour FIFA et PES."
                balanceLabel.setTextColor(SEGA_ACCENT)
            } else if (balanceLabel.text.startsWith("SEGA Football")) {
                balanceLabel.text = when {
                    !loggedIn -> "Connectez-vous pour voir vos crédits et générer un coupon."
                    isAdminAccount -> "Compte administrateur · génération sans débit."
                    else -> "Chargement de votre solde de prédictions…"
                }
                balanceLabel.setTextColor(if (loggedIn) LIME else MUTED)
            }
            generateButton?.text = when {
                sega -> "✦   Générer le coupon SEGA"
                loggedIn -> "✦   Générer le coupon"
                else -> "Se connecter pour générer le coupon"
            }
            market.setOptions(marketChoices(couponWorld))
            auto.setOptions(autoChoices(couponWorld))
            updateMarketControls()
        }
        renderCouponWorld()
        form.addView(fieldLabel("Niveau de risque"))
        val risks = listOf("Super Safe · 70%" to 70, "Safe · 55%" to 55, "Agressif · 40%" to 40)
        val risk = spinner(risks.map { it.first }, "Niveau de risque")
        risk.setSelection(risks.indexOfFirst { it.second == lastCouponSettings.optInt("risk_threshold", 55) }.coerceAtLeast(0))
        form.addView(risk, fullWidth())
        form.addView(label("Seuil minimal de probabilité estimée : choisissez 70%, 55% ou 40%. Ce seuil ne garantit pas le résultat.", 10f, MUTED).withMargin(top = 4))
        form.addView(fieldLabel("Nombre de matchs"))
        val count = spinner((1..10).map { "$it" }, "Nombre de matchs")
        count.contentDescription = "Nombre de matchs, de 1 à 10"
        count.setSelection(lastCouponSettings.optInt("count", 3).coerceIn(1, 10) - 1)
        form.addView(count, fullWidth())
        form.addView(fieldLabel("Délai minimum avant coup d'envoi"))
        val leadChoices = listOf(5, 10, 15, 30)
        val lead = spinner(leadChoices.map { "≥ $it min" }, "Délai minimum avant coup d'envoi")
        lead.setSelection(leadChoices.indexOf(lastCouponSettings.optInt("min_lead_minutes", 10)).coerceAtLeast(0))
        form.addView(lead, fullWidth())
        form.addView(label("Un match dont le coup d'envoi est plus proche est écarté : il faut le temps de confirmer et de créer le code bookmaker. Le football réel applique au moins 15 min, le virtuel au moins 5 min.", 10f, MUTED).withMargin(top = 4))
        content.addView(form, fullWidth().also { it.bottomMargin = dp(12) })
        val generate = actionButton(if (loggedIn) "✦   Générer le coupon" else "Se connecter pour générer le coupon") {
            val segaCouponWorld = couponWorld == "sega"
            if (!hasSession()) {
                showLogin("Connectez-vous pour générer un coupon.")
                return@actionButton
            }
            if (!isAdminAccount && availableCredits != null && availableCredits!! <= 0 && !trialAvailable) {
                Toast.makeText(this, "Aucun crédit disponible. Choisissez une offre pour recharger votre compte.", Toast.LENGTH_LONG).show()
                showOffers(origin = "coupon")
                return@actionButton
            }
            val engineKey = currentEngineKey()
            if (engineKey in listOf("old", "auto", "oracxpred", "master", "pitch", "solana")) couponVirtualEngine = engineKey
            val pesWorld = couponWorld == "pes"
            val payload = JSONObject()
                .put("league", if (couponWorld == "real" || pesWorld || segaCouponWorld) "Toutes"
                    else leagueFamilies[leagueFamily.selectedItemPosition].second)
                .put("leagues", if (couponWorld == "real") JSONArray(couponRealLeagues.toList()) else JSONArray())
                .put("market", market.selectedItem.toString())
                .put("auto_type", auto.selectedItem.toString())
                .put("count", count.selectedItemPosition + 1)
                .put("risk_threshold", risks[risk.selectedItemPosition].second)
                .put("prediction_engine", engineKey)
                .put("world", couponWorld)
                .put("min_lead_minutes", leadChoices[lead.selectedItemPosition])
                .put("virtual_engine", couponVirtualEngine)
            if (segaCouponWorld) {
                val checked = JSONArray()
                for ((groupId, box) in segaGroupChecks) if (box.isChecked) checked.put(groupId)
                payload.put("sega_groups", checked)
            }
            lastCouponSettings = JSONObject(payload.toString())
            generateCoupon(payload)
        }
        generateButton = generate
        generate.text = when {
            couponWorld == "sega" -> "✦   Générer le coupon SEGA"
            loggedIn -> "✦   Générer le coupon"
            else -> "Se connecter pour générer le coupon"
        }
        content.addView(generate, fullWidth())
        tutorialAnchors["coupon.generate"] = generate
        content.addView(label("Si votre compte utilise un essai ou des crédits, l’application vous demandera de confirmer avant de les consommer. Le code bookmaker (888starz, 1xBet, Coldbet, Paripesa ou Betwinner) se crée ensuite, une fois le coupon enregistré.", 12f, MUTED).withMargin(top = 12))
    }

    private fun generateSegaCoupon(payload: JSONObject) {
        val count = payload.optInt("count", 3).coerceIn(1, 10)
        val groupArray = payload.optJSONArray("sega_groups")
        val groups: Set<Int>? = if (groupArray == null || groupArray.length() == 0) null else {
            val set = LinkedHashSet<Int>()
            for (i in 0 until groupArray.length()) set.add(groupArray.optInt(i))
            set
        }
        val replay = JSONObject(payload.toString())
        request(
            "Le modèle SEGA analyse les matchs…",
            longRunning = true,
            task = {
                val feed = SegaEngine.fetchFeed()
                if (!feed.optBoolean("Success")) {
                    ApiResult(false, 0, JSONObject().put("error",
                        feed.optString("Error").ifBlank { SegaEngine.FEED_UNAVAILABLE }).toString())
                } else {
                    val arr = feed.optJSONArray("Value") ?: JSONArray()
                    val games = ArrayList<JSONObject>()
                    for (i in 0 until arr.length()) {
                        val game = arr.optJSONObject(i) ?: continue
                        if (matchStatus(game) == "Terminé") continue
                        games.add(game)
                    }
                    if (games.isEmpty()) {
                        ApiResult(true, 200, JSONObject()
                            .put("success", true)
                            .put("is_sega", true)
                            .put("selections_count", 0)
                            .put("picks", JSONArray())
                            .put("message", SegaEngine.NO_GAMES_MESSAGE)
                            .put("_replay", replay)
                            .toString())
                    } else {
                        val (models, modelInfo) = SegaEngine.fetchPredictions(games)
                        val result = SegaEngine.buildCouponResult(games, models, modelInfo, count, groups, replay)
                        ApiResult(true, 200, result.toString())
                    }
                }
            }
        ) { result ->
            val json = result.jsonOrNull()
            if (!result.ok || json == null || !json.optBoolean("success")) {
                showCouponForm()
                content.addView(messageCard(
                    json?.optString("error")?.takeIf(String::isNotBlank)
                        ?: result.errorMessage(SegaEngine.FEED_UNAVAILABLE)
                ), fullWidth().also { it.topMargin = dp(8) })
                content.addView(actionButton("Réessayer avec les mêmes options") { generateCoupon(JSONObject(lastCouponSettings.toString())) },
                    fullWidth().also { it.topMargin = dp(7) })
                return@request
            }
            confirmSegaCoupon(json)
        }
    }

    private fun confirmSegaCoupon(json: JSONObject) {
        val picks = json.optJSONArray("picks") ?: JSONArray()
        if (picks.length() == 0) {
            showCouponResults(json)
            return
        }
        request("Vérification de l'accès au coupon SEGA…", showImmediately = true, task = {
            api.post("/api/sega/coupon/access",
                JSONObject().put("picks", picks).put("count", picks.length()))
        }) { access ->
            val response = access.jsonOrNull()
            if (!access.ok || response?.optBoolean("success") != true) {
                showCouponForm()
                content.addView(messageCard(
                    response?.optString("error")?.takeIf(String::isNotBlank)
                        ?: access.errorMessage("Le coupon SEGA n’a pas pu être confirmé.")
                ), fullWidth().also { it.topMargin = dp(8) })
                if (access.status == 403) {
                    content.addView(actionButton("Recharger mes prédictions") { showOffers(origin = "coupon") },
                        fullWidth().also { it.topMargin = dp(8) })
                }
                content.addView(actionButton("Réessayer avec les mêmes options") {
                    generateCoupon(JSONObject(lastCouponSettings.toString()))
                }, fullWidth().also { it.topMargin = dp(7) })
                return@request
            }
            if (response.optBoolean("confirmation_required") != true) {
                showCouponResults(mergeSegaCoupon(json, response))
                return@request
            }
            // Essai = 1 sélection, crédits = solde disponible : le serveur
            // renvoie les matchs réellement autorisés pour ce coupon.
            val allowed = response.optJSONArray("allowed_match_ids")
            if (allowed != null && allowed.length() > 0) {
                val allow = HashSet<String>()
                for (i in 0 until allowed.length()) allow.add(allowed.optString(i))
                val kept = JSONArray()
                for (i in 0 until picks.length()) {
                    val pick = picks.optJSONObject(i) ?: continue
                    if (allow.contains(pick.optString("match_id"))) kept.put(pick)
                }
                if (kept.length() > 0) {
                    json.put("picks", kept)
                    json.put("selections_count", kept.length())
                }
            }
            val trial = response.optBoolean("trial_prediction")
            AlertDialog.Builder(this)
                .setTitle(if (trial) "🎁 Confirmer le coupon d’essai" else "Confirmer le coupon SEGA")
                .setMessage(response.optString("message") + lastCreditNotice(
                    trial, response.optInt("credits_remaining", -1), response.optInt("credits_to_use", 1)))
                .setNegativeButton("Annuler", null)
                .setPositiveButton(if (trial) "Confirmer l’essai" else "Confirmer et utiliser les crédits") { _, _ ->
                    request("Enregistrement du coupon SEGA…", showImmediately = true, task = {
                        api.post("/api/sega/coupon/access", JSONObject()
                            .put("confirm", true)
                            .put("confirmation_token", response.optString("confirmation_token")))
                    }) { confirmed ->
                        val charged = confirmed.jsonOrNull()
                        if (!confirmed.ok || charged?.optBoolean("success") != true) {
                            showCouponForm()
                            content.addView(messageCard(
                                charged?.optString("error")?.takeIf(String::isNotBlank)
                                    ?: confirmed.errorMessage("Le coupon SEGA n’a pas pu être confirmé.")
                            ), fullWidth().also { it.topMargin = dp(8) })
                        } else {
                            val merged = mergeSegaCoupon(json, charged)
                            if (!isAdminAccount && charged.optBoolean("credit_charged")) {
                                refreshCreditBadge(charged.optInt("credits_remaining", 0))
                            }
                            showCouponResults(merged)
                        }
                    }
                }.show()
        }
    }

    /** Fusionne la réponse serveur (sélections retenues, code, solde) avec le calcul SEGA local. */
    private fun mergeSegaCoupon(base: JSONObject, paid: JSONObject): JSONObject {
        val merged = JSONObject(base.toString())
        merged.put("is_sega", true)
        merged.put("confirmation_required", false)
        val serverPicks = paid.optJSONArray("picks")
        val localCount = base.optJSONArray("picks")?.length() ?: 0
        if (serverPicks != null && serverPicks.length() > 0) {
            if (serverPicks.length() != localCount) {
                merged.remove("value_edge")
                merged.remove("value")
            }
            merged.put("picks", serverPicks)
            merged.put("selections_count", serverPicks.length())
        }
        for (key in listOf("coupon_code", "credits_remaining", "credit_charged",
            "trial_prediction", "total_odds_source")) {
            if (paid.has(key) && !paid.isNull(key)) merged.put(key, paid.opt(key)) else merged.remove(key)
        }
        for (key in listOf("total_odds", "fair_total_odds")) {
            if (paid.has(key)) merged.put(key, paid.opt(key)) else merged.remove(key)
        }
        return merged
    }

    private fun generateCoupon(payload: JSONObject) {
        if (payload.optString("world") == "sega") {
            generateSegaCoupon(payload)
            return
        }
        request(
            "Les moteurs analysent les matchs…",
            longRunning = true,
            cancelNote = "Chargement annulé. Si un coupon a été créé, il apparaît dans l’historique.",
            task = { api.post("/api/coupon/generate", payload) }
        ) { result ->
            val json = result.jsonOrNull()
            if (!result.ok || json == null || !json.optBoolean("success")) {
                val serverText = if (json == null && result.body.isNotBlank()) org.jsoup.Jsoup.parse(result.body).body().text().take(220) else ""
                val message = json?.optString("error")?.takeIf(String::isNotBlank) ?: when (result.status) {
                    401 -> "Votre session a expiré. Reconnectez-vous puis réessayez."
                    403 -> "Aucun crédit de prédiction disponible. Votre solde est affiché dans le générateur; demandez à un administrateur de le recharger."
                    429 -> "Trop de générations rapprochées. Patientez une minute puis réessayez."
                    in 500..599 -> "Le serveur de génération a rencontré une erreur (HTTP ${result.status}). Réessayez dans un instant."
                    0 -> result.errorMessage("Connexion impossible au serveur.")
                    else -> result.errorMessage("Génération refusée par le serveur (HTTP ${result.status}).")
                }
                showCouponForm()
                content.addView(messageCard(message + if (serverText.isNotBlank()) "\n$serverText" else ""), fullWidth().also { it.topMargin = dp(8) })
                if (result.status == 403) {
                    content.addView(actionButton("Recharger mes prédictions") { showOffers(origin = "coupon") }, fullWidth().also { it.topMargin = dp(8) })
                }
                content.addView(actionButton("Réessayer avec les mêmes options") { generateCoupon(JSONObject(lastCouponSettings.toString())) }, fullWidth().also { it.topMargin = dp(7) })
                val contact = json?.optJSONObject("contact")
                contact?.optString("url")?.takeIf(String::isNotBlank)?.let { url ->
                    content.addView(actionButton("Voir les offres WhatsApp") { navigateNative(url) }, fullWidth().also { it.topMargin = dp(8) })
                }
                contact?.optString("custom_url")?.takeIf(String::isNotBlank)?.let { url ->
                    content.addView(secondaryButton("Discuter d’une offre personnalisée") { navigateNative(url) }, fullWidth().also { it.topMargin = dp(7) })
                }
                contact?.optString("number")?.takeIf(String::isNotBlank)?.let { content.addView(label("Contact WhatsApp · +$it", 12f, MUTED).withMargin(top = 8)) }
                return@request
            }
            if (json.optBoolean("confirmation_required")) {
                val token = json.optString("confirmation_token")
                val count = json.optInt("credits_to_use", 1)
                val trial = json.optBoolean("trial_prediction")
                val remaining = json.optInt("credits_remaining", -1)
                val base = if (trial) "Cette action utilisera votre prédiction d’essai. Continuer ?"
                    else "Cette action utilisera $count crédit(s)" +
                        (if (remaining >= 0) " sur un solde de $remaining" else "") + ". Continuer ?"
                AlertDialog.Builder(this)
                    .setTitle(if (trial) "Confirmer l’essai" else "Confirmer l’utilisation des crédits")
                    .setMessage(base + lastCreditNotice(trial, remaining, count))
                    .setNegativeButton("Annuler") { _, _ -> cancelCoupon(token) }
                    .setPositiveButton("Confirmer") { _, _ -> confirmCoupon(token) }
                    .setOnCancelListener { cancelCoupon(token) }
                    .show()
                showCouponResults(json)
            } else {
                showCouponResults(json)
            }
        }
    }

    private fun confirmCoupon(token: String) {
        request(
            "Enregistrement du coupon…",
            longRunning = true,
            cancelNote = "Chargement annulé. Vérifiez l’historique : le coupon a peut-être été enregistré.",
            task = { api.post("/api/coupon/generate", JSONObject().put("confirm", true).put("confirmation_token", token)) }
        ) { result ->
            val json = result.jsonOrNull()
            if (!result.ok || json == null || !json.optBoolean("success")) {
                showCouponForm()
                content.addView(messageCard(json?.optString("error") ?: result.errorMessage("La confirmation a échoué.")))
            } else showCouponResults(json)
        }
    }

    private fun cancelCoupon(token: String) {
        request("Annulation…", { api.post("/api/coupon/generate", JSONObject().put("cancel_confirmation", true).put("confirmation_token", token)) }) {
            showCouponForm()
            Toast.makeText(this, "Génération annulée.", Toast.LENGTH_SHORT).show()
        }
    }

    private fun showCouponResults(json: JSONObject) {
        noteScreen("coupon-result") { showCouponResults(json) }
        clearContent()
        // Le solde vient de changer : le cache de compte n'est plus valable.
        invalidateAccountSummary()
        sectionTitle("Résultat du coupon", "${json.optInt("selections_count", json.optJSONArray("picks")?.length() ?: 0)} sélection(s)")
        if (json.has("credits_remaining")) {
            val balance = json.optInt("credits_remaining")
            val plural = if (balance > 1) "s" else ""
            // Avant confirmation, le solde n'a pas bougé ; après, la pastille
            // doit suivre immédiatement le débit affiché à l'écran.
            if (!json.optBoolean("confirmation_required") && !isAdminAccount) {
                refreshCreditBadge(balance)
            }
            content.addView(messageCard(when {
                isAdminAccount -> "Compte administrateur · aucun crédit débité."
                // Avant la confirmation, ce nombre est le solde courant : le débit
                // n'a pas encore eu lieu. L'annoncer « restant » serait faux.
                json.optBoolean("confirmation_required") ->
                    "Solde actuel · $balance prédiction$plural · aucun débit avant votre confirmation"
                else -> "Solde restant · $balance prédiction$plural"
            }), fullWidth().also { it.bottomMargin = dp(10) })
        }
        val appliedRisk = if (json.has("risk_threshold_applied")) json.optInt("risk_threshold_applied", 0) else 0
        if (appliedRisk > 0) {
            val requested = json.optInt("risk_threshold_requested", appliedRisk)
            content.addView(label(
                "Seuil de probabilité appliqué · ≥$appliedRisk%" +
                    (if (json.optBoolean("risk_threshold_adapted") && requested != appliedRisk)
                        " (adapté au marché, seuil demandé $requested%)" else ""),
                10f, MUTED).withMargin(top = 6))
        }
        json.optJSONObject("kickoff_rule")?.let { rule ->
            val appliedLead = rule.optInt("applied_min_lead_minutes", 0)
            if (appliedLead > 0) {
                val requestedLead = rule.optInt("requested_min_lead_minutes", appliedLead)
                val horizon = rule.optInt("horizon_minutes", 0) / 60
                content.addView(label(
                    "Coup d'envoi minimum · ≥ $appliedLead min" +
                        (if (requestedLead != appliedLead)
                            " (demandé $requestedLead min, plancher appliqué)" else "") +
                        " · horizon $horizon h",
                    10f, MUTED).withMargin(top = 4))
            }
        }
        val exceptionNotice = json.optString("quote_notice").takeIf {
            json.optBoolean("model_odds_only") && it.isNotBlank() && it != "null"
        }
        if (exceptionNotice != null) {
            content.addView(messageCard(exceptionNotice))
        }
        if (json.optBoolean("confirmation_required")) {
            content.addView(messageCard("Vérifiez les paramètres, puis confirmez ou annulez dans la boîte de dialogue."))
            addCouponDiagnostics(json)
            return
        }
        val picks = json.optJSONArray("picks") ?: JSONArray()
        if (picks.length() == 0) {
            content.addView(messageCard(json.optString("message", "Aucune sélection disponible.")))
            addCouponRetryActions()
        }
        for (i in 0 until picks.length()) {
            val pick = picks.optJSONObject(i) ?: continue
            val card = cardColumn()
            val leagueRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
            leagueRow.addView(logoView(pick.optString("league_logo"), pick.optString("league", "Football"), 22), LinearLayout.LayoutParams(dp(22), dp(22)))
            leagueRow.addView(label(pick.optString("league", "Football") + " · " + pick.optString("kickoff", ""), 11f, LIME, bold = true).apply { setPadding(dp(6), 0, 0, 0) })
            card.addView(leagueRow)
            val teams = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL; setPadding(0, dp(8), 0, 0) }
            val home = pick.optString("home", "Domicile"); val away = pick.optString("away", "Extérieur")
            teams.addView(logoView(pick.optString("home_logo"), home, 40), LinearLayout.LayoutParams(dp(40), dp(40)))
            teams.addView(label(home, 14f, WHITE, bold = true).apply { setPadding(dp(7), 0, dp(4), 0) }, LinearLayout.LayoutParams(0, -2, 1f))
            teams.addView(label("vs", 11f, MUTED))
            teams.addView(label(away, 14f, WHITE, bold = true).apply { gravity = Gravity.RIGHT; setPadding(dp(4), 0, dp(7), 0) }, LinearLayout.LayoutParams(0, -2, 1f))
            teams.addView(logoView(pick.optString("away_logo"), away, 40), LinearLayout.LayoutParams(dp(40), dp(40)))
            card.addView(teams)
            card.addView(label(pick.optString("market", "Marché") + " — " + pick.optString("selection", "Sélection"), 14f, WHITE).withMargin(top = 7))
            val segaPick = pick.optBoolean("is_sega")
            val oddsOnly = pick.optBoolean("odds_only")
            if (oddsOnly) {
                card.addView(label("Moteur Solana PES indisponible · cote du flux seule", 12f, MUTED).withMargin(top = 7))
                card.addView(label("Cote du flux ${jsonText(pick, "book_odds")} · sélection la moins chère du marché", 12f, MUTED).withMargin(top = 5))
            } else {
                card.addView(label(
                    if (segaPick) "Probabilité ${pick.optString("probability", "—")}% · modèle SEGA"
                    else if (pick.optBoolean("is_pes")) "Probabilité ${pick.optString("probability", "—")}% · moteur Solana PES"
                    else "Probabilité ${pick.optString("probability", "—")}% · accord ${pick.optString("agreement", "—")}",
                    12f, MUTED).withMargin(top = 7))
                card.addView(label(
                    if (pick.optBoolean("model_odds_only"))
                        "Cote modèle ${jsonText(pick, "fair_odds")} · non coté par 888starz (exception)"
                    else if (segaPick) "Cote du flux ${jsonText(pick, "book_odds")} · cote juste ${jsonText(pick, "fair_odds")}"
                    else if (pick.optBoolean("is_pes")) "Cote du flux ${jsonText(pick, "book_odds")} · cote juste ${jsonText(pick, "fair_odds")}"
                    else "Cote réelle ${jsonText(pick, "book_odds")} · cote juste ${jsonText(pick, "fair_odds")}",
                    12f, MUTED).withMargin(top = 5))
            }
            // L'écart entre la probabilité du modèle et la cote réellement proposée
            // est la seule information qui distingue un pari intéressant d'un pari
            // cherché. Affiché ici dans les deux sens, y compris quand il est nul.
            val edgePercent = if (pick.has("edge") && pick.opt("edge") != JSONObject.NULL)
                pick.optString("edge").toDoubleOrNull() else null
            if (edgePercent != null) {
                card.addView(label(
                    if (edgePercent > 0) "Avantage sur cette cote · +${"%.1f".format(edgePercent * 100)} points, le modèle estime ce choix plus souvent que le bookmaker ne le paie"
                    else "Cote déjà trop basse · ${"%.1f".format(edgePercent * 100)} points, ce choix est payé moins cher que son vrai risque",
                    12f, if (edgePercent > 0) LIME else WARN).withMargin(top = 6))
            }
            val proof = pick.optJSONObject("evidence")
            if (proof != null) {
                val pValue = if (proof.has("p_value") && proof.opt("p_value") != JSONObject.NULL)
                    proof.optString("p_value").toDoubleOrNull() else null
                val accuracy = if (proof.has("model_accuracy") && proof.opt("model_accuracy") != JSONObject.NULL)
                    proof.optString("model_accuracy").toDoubleOrNull() else null
                val baseline = if (proof.has("baseline_accuracy") && proof.opt("baseline_accuracy") != JSONObject.NULL)
                    proof.optString("baseline_accuracy").toDoubleOrNull() else null
                val improvement = if (proof.has("improvement") && proof.opt("improvement") != JSONObject.NULL)
                    proof.optString("improvement").toDoubleOrNull() else null
                val proofText = when {
                    accuracy != null && baseline != null ->
                        "Preuve du modèle · ${"%.0f".format(accuracy * 100)} % de réussite contre ${"%.0f".format(baseline * 100)} % pour la référence" +
                            (if (pValue != null) " · p = ${"%.2g".format(pValue)}" else "")
                    improvement != null ->
                        "Preuve du modèle · erreur moyenne réduite de ${"%.2f".format(improvement)} but par match par rapport à la référence"
                    proof.optString("source") == "Solana PES" ->
                        "Moteur Solana PES · probabilités calibrées sur 192 111 matchs, sans garantie de résultat"
                    else -> "Preuve du modèle publiée par Pitch Oracle sur cette ligue"
                }
                card.addView(label(proofText, 11f, MUTED).withMargin(top = 4))
            }
            val odds = pick.optJSONArray("odds_1x2") ?: JSONArray()
            if (odds.length() > 0) card.addView(label("Cotes 1X2 · " + (0 until odds.length()).mapNotNull { odds.optJSONObject(it)?.let { odd -> "${odd.optString("label")} ${odd.optString("cote")}" } }.joinToString(" · "), 11f, MUTED).withMargin(top = 4))
            val providers = pick.optJSONArray("providers") ?: JSONArray()
            if (providers.length() > 0) card.addView(label("Sources · " + (0 until providers.length()).joinToString(", ") { providers.optString(it) }, 10f, MUTED).withMargin(top = 4))
            val quoteStatus = pick.optString("bookmaker_market_status").takeIf { it.isNotBlank() && it != "null" }
            val candidates = pick.optJSONArray("bookmaker_odds_candidates") ?: JSONArray()
            val candidateText = (0 until candidates.length()).mapNotNull { candidates.optJSONObject(it) }.joinToString(" · ") { candidate ->
                "${candidate.optString("indicator")} ${candidate.optString("odds")} (${candidate.optString("source")})"
            }
            if (quoteStatus == "line_required") {
                // Le flux publie plusieurs lignes pour ce match : sans la ligne
                // demandée, la cote ne peut pas être associée. On montre les
                // lignes réelles au lieu du statut interne du fournisseur.
                card.addView(label(
                    "Starz Relay · ligne à préciser pour ${pick.optString("market", "ce marché")}" +
                        (if (candidateText.isNotBlank()) " · $candidateText" else ""),
                    10f, MUTED).withMargin(top = 4))
            } else {
                val relay = pick.optString("bookmaker_market_indicator").takeIf(String::isNotBlank)
                if (relay != null) card.addView(label("Indicateur Starz Relay · $relay", 10f, MUTED).withMargin(top = 4))
                if (quoteStatus != null) card.addView(label("Correspondance cote bookmaker · $quoteStatus", 10f, MUTED).withMargin(top = 3))
                if (candidateText.isNotBlank()) {
                    card.addView(label("Cotes proposées pour la ligne · $candidateText", 10f, MUTED).withMargin(top = 3))
                }
            }
            val autoReason = pick.optString("auto_reason").takeIf { it.isNotBlank() && it != "null" }
            val evidence = pick.optJSONObject("evidence")
            val engineNote = when {
                evidence?.optString("source") == "CALIBRE" -> {
                    val profiles = evidence.optJSONObject("team_profiles") ?: JSONObject()
                    val profileNames = profiles.names()
                    val leagueAverage = profileNames != null && (0 until profileNames.length()).any { index ->
                        profiles.optString(profileNames.optString(index)) == "moyenne_ligue"
                    }
                    " · CALIBRE ${evidence.optString("reliability", "—")}${if (leagueAverage) " · moyenne de ligue" else ""}"
                }
                evidence?.optString("source") == "Solana 1X" -> {
                    val accuracy = Math.round(evidence.optDouble("accuracy_1x2", 0.0) * 100)
                    val baseline = Math.round(evidence.optDouble("baseline_1x2", 0.0) * 100)
                    " · Solana 1X ${evidence.optString("reliability", "—")} · $accuracy% contre $baseline% de référence"
                }
                else -> ""
            }
            val confidenceLine = if (oddsOnly)
                "Mode · PES · moteur Solana PES indisponible, cote du flux seule"
            else
                "Confiance ${pick.optString("confidence", "—")} · moteur ${pick.optString("prediction_engine", pick.optString("actual_engine", "—"))}$engineNote${if (pick.optBoolean("used_fallback") || pick.optBoolean("fallback_used")) " · repli moteur utilisé" else ""}${if (autoReason != null) " · $autoReason" else ""}"
            card.addView(label(confidenceLine, 10f, MUTED).withMargin(top = 4))
            content.addView(card, fullWidth().also { it.bottomMargin = dp(11) })
        }
        if (json.optBoolean("is_sega") && picks.length() > 0) {
            if (json.has("value_edge")) {
                val edge = json.optInt("value_edge")
                val value = json.optBoolean("value")
                content.addView(label(
                    if (value) "Valeur +$edge % : la chance du modèle dépasse la cote."
                    else "Pas de valeur ($edge %) : la chance du modèle reste sous la cote.",
                    12f, if (value) SEGA_ACCENT else MUTED, bold = true
                ).withMargin(top = 4, bottom = 4))
            }
            if (!json.has("fair_total_odds")) {
                val covered = json.optInt("covered_count", picks.length())
                content.addView(label(
                    "$covered/${picks.length()} paris couverts par le modèle, donc pas de chance combinée pour ce coupon.",
                    11f, MUTED
                ).withMargin(top = 2, bottom = 4))
            }
        }
        val totalOdds = json.optString("total_odds").takeIf { it.isNotBlank() && it != "null" }
        val fairOdds = json.optString("fair_total_odds").takeIf { it.isNotBlank() && it != "null" }
        if (totalOdds != null || fairOdds != null) {
            val oddsSource = json.optString("total_odds_source", "Starz Relay Dash").takeIf { it.isNotBlank() } ?: "cotes du bookmaker"
            content.addView(messageCard(
                if (json.optBoolean("model_odds_only") && totalOdds == null)
                    "Cote réelle combinée indisponible · exception modèle (parité / score exact) · cote juste indicative × ${fairOdds ?: "—"}"
                else "$oddsSource · cote combinée × ${totalOdds ?: "—"}${if (fairOdds != null) " · cote juste indicative × $fairOdds" else ""}"),
                fullWidth().also { it.bottomMargin = dp(9) })
        }
        if (picks.length() > 0) {
            content.addView(actionButton("Télécharger l’image dans ma galerie") {
                // La fiche de l'image conserve les filtres qui ont produit ce
                // coupon : la galerie pourra les rejouer sans les retaper.
                val replay = JSONObject(lastCouponSettings.toString())
                saveCouponImage(JSONObject(json.toString()).put("_replay", replay))
            }, fullWidth().also { it.bottomMargin = dp(11) })
            content.addView(secondaryButton("Copier le coupon") {
                val recap = (0 until picks.length()).mapNotNull { picks.optJSONObject(it) }.joinToString("\n") { pick -> "${pick.optString("home")} - ${pick.optString("away")} : ${pick.optString("market")} / ${pick.optString("selection")} (${if (pick.optBoolean("odds_only")) "cote ${pick.optString("book_odds")} · moteur PES indisponible" else "${pick.optString("probability")}%"})" }
                val clipboard = getSystemService(Context.CLIPBOARD_SERVICE) as android.content.ClipboardManager
                clipboard.setPrimaryClip(android.content.ClipData.newPlainText("Coupon ORACXPRED", recap))
                Toast.makeText(this, "Coupon copié dans le presse-papiers.", Toast.LENGTH_SHORT).show()
            }, fullWidth().also { it.bottomMargin = dp(9) })
        }
        val code = json.optString("coupon_code")
        if (code.isNotBlank() && code != "null") {
            content.addView(messageCard("Coupon enregistré · $code"))
            if (picks.length() > 0) addBookmakerCodePanel(content, code)
            // Le résultat sera vérifié en arrière-plan par WorkManager, même si
            // l’utilisateur ferme l’application avant la fin des matchs.
            NotificationStore(this).trackCoupon(code, "pending")
            NotificationScheduler.scheduleImmediate(this)
        }
        if (json.optBoolean("is_sega") && picks.length() > 0 && (code.isBlank() || code == "null")) {
            addBookmakerCodePanel(
                content,
                title = "Code bookmaker du coupon SEGA",
                intro = "Même ticket que FIFA et PES : choisissez la marque, puis créez le code du coupon SEGA avant la fin des matchs."
            ) { choice ->
                api.post("/api/sega/coupon/bookmaker-code",
                    JSONObject().put("bookmaker", choice).put("picks", picks))
            }
        }
        if (json.has("credits_remaining") && !isAdminAccount) {
            NotificationScheduler.handleCreditBalance(this, json.optInt("credits_remaining"))
        }
        val trace = json.optJSONObject("engine")
        if (trace != null) {
            val requestedEngine = trace.optString("requested_engine", "—")
            val actualEngines = trace.optJSONArray("actual_engines")?.let { arr -> (0 until arr.length()).joinToString(", ") { arr.optString(it) } }.orEmpty().ifBlank { "—" }
            val mix = trace.optJSONArray("engine_mix")?.let { arr ->
                (0 until arr.length()).mapNotNull { arr.optJSONObject(it) }.joinToString(" · ") { row ->
                    val legs = row.optInt("legs")
                    "${row.optString("label")} · $legs jambe${if (legs > 1) "s" else ""}"
                }
            }.orEmpty()
            val mixLine = if (requestedEngine == "auto" && mix.isNotBlank()) " · répartition $mix" else ""
            content.addView(label("Détails de génération · moteur demandé $requestedEngine · moteur(s) réel(s) $actualEngines · repli ${if (trace.optBoolean("fallback_used")) "oui" else "non"}$mixLine", 10f, MUTED).withMargin(bottom = 8))
        }
        // Sans ces trois blocs, un coupon vide ne dit pas pourquoi : le web les
        // affiche déjà, l'application doit donner les mêmes causes.
        addCouponDiagnostics(json)
        content.addView(actionButton("Nouveau coupon") { showCouponForm() }, fullWidth())
    }

    private fun addCouponDiagnostics(json: JSONObject) {
        val providers = json.optJSONArray("providers") ?: JSONArray()
        if (providers.length() > 0) {
            val text = (0 until providers.length()).mapNotNull { providers.optJSONObject(it) }.joinToString(" · ") { row ->
                val ok = row.optInt("ok")
                "${row.optString("name", "Source")} $ok/${ok + row.optInt("failed")}"
            }
            if (text.isNotBlank()) {
                content.addView(label("État des moteurs · $text", 10f, MUTED).withMargin(top = 6))
            }
        }
        val diagnostics = json.optJSONArray("market_diagnostics") ?: JSONArray()
        if (diagnostics.length() > 0) {
            val text = (0 until diagnostics.length()).mapNotNull { diagnostics.optJSONObject(it) }.joinToString(" · ") { row ->
                val total = row.optInt("provider_total")
                val consensus = if (total > 0) "${row.optInt("provider_count")}/$total sources · " else ""
                "${row.optString("home")} – ${row.optString("away")} : $consensus${row.optString("reason", "marché indisponible")}"
            }
            if (text.isNotBlank()) {
                content.addView(label("Disponibilité du marché · $text", 10f, MUTED).withMargin(top = 4))
            }
        }
        val feed = json.optJSONObject("feed")
        if (feed != null) {
            val source = feed.optString("source", "indisponible")
            val age = if (feed.optBoolean("stale")) "cache de secours" else "flux courant"
            val updated = feed.optString("updated_at").takeIf { it.isNotBlank() && it != "null" }
            content.addView(label(
                "Flux matchs · $source · $age" + (if (updated != null) " · mis à jour ${isoUtcDate(updated)}" else ""),
                10f, MUTED).withMargin(top = 4))
        }
    }

    private fun bookmakerSide(selection: String, home: String, away: String): String {
        val key = selection.trim().lowercase()
        return when {
            key in setOf("nul", "match nul", "x", "draw") -> "DRAW"
            key == "plus" || key.startsWith("plus ") || key == "over" -> "OVER"
            key == "moins" || key.startsWith("moins ") || key == "under" -> "UNDER"
            key in setOf("oui", "yes") -> "YES"
            key in setOf("non", "no") -> "NO"
            key in setOf("1x", "12", "x2") -> key.uppercase()
            key in setOf("pair", "even") -> "PAIR"
            key in setOf("impair", "odd") -> "IMPAIR"
            selection.equals(home, ignoreCase = true) -> "HOME"
            selection.equals(away, ignoreCase = true) -> "AWAY"
            else -> ""
        }
    }

    /** Libellé public d'une marque 1xPlatform, à partir de la clé du serveur. */
    private fun bookmakerLabel(key: String): String = when (key.trim().lowercase()) {
        "1xbet" -> "1xBet"
        "coldbet" -> "Coldbet"
        "paripesa" -> "Paripesa"
        "betwinner" -> "Betwinner"
        else -> "888starz"
    }

    private fun addMatchCodeTicket(
        parent: LinearLayout,
        home: String,
        away: String,
        market: String,
        selection: String,
        create: (String) -> ApiResult
    ) {
        val bookmakers = listOf(
            "888starz" to "888starz",
            "1xbet" to "1xBet",
            "coldbet" to "Coldbet",
            "paripesa" to "Paripesa",
            "betwinner" to "Betwinner"
        )
        var chosen = "888starz"
        val ticket = cardColumn().apply {
            background = GradientDrawable().apply {
                setColor(PANEL)
                cornerRadius = dp(22).toFloat()
                setStroke(dp(1), SOFT_PURPLE)
            }
        }
        ticket.addView(label("CODE DU MATCH", 11f, LIME, bold = true).apply { letterSpacing = 0.16f })
        ticket.addView(label("$home  —  $away", 18f, WHITE, bold = true).withMargin(top = 8))
        val caption = listOf(market, selection).filter { it.isNotBlank() }.joinToString(" · ")
        if (caption.isNotBlank()) ticket.addView(label(caption, 13f, MUTED).withMargin(top = 3))
        val chips = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val chipButtons = bookmakers.map { (value, name) ->
            Button(this).apply {
                text = name
                tag = value
                isAllCaps = false
                textSize = 13f
                minHeight = dp(42)
                minimumHeight = dp(42)
                stateListAnimator = null
            }
        }
        fun paintChips() {
            chipButtons.forEach { button ->
                val on = button.tag == chosen
                button.setTextColor(if (on) ACCENT_DARK else WHITE)
                button.background = GradientDrawable().apply {
                    setColor(if (on) SOFT_PURPLE else PANEL)
                    cornerRadius = dp(14).toFloat()
                    setStroke(dp(1), if (on) LIME else LINE)
                }
            }
        }
        // Quatre marques : deux par ligne, sinon les libellés sont tronqués
        // sur un écran de téléphone.
        chipButtons.chunked(2).forEachIndexed { rowIndex, row ->
            val line = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
            row.forEachIndexed { column, button ->
                button.setOnClickListener {
                    chosen = button.tag as String
                    paintChips()
                }
                line.addView(button, LinearLayout.LayoutParams(0, -2, 1f).apply {
                    if (column > 0) marginStart = dp(8)
                })
            }
            chips.addView(line, fullWidth().also { if (rowIndex > 0) it.topMargin = dp(8) })
        }
        paintChips()
        ticket.addView(chips, fullWidth().also { it.topMargin = dp(14) })
        val plate = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setPadding(dp(12), dp(16), dp(12), dp(16))
            background = GradientDrawable().apply {
                setColor(SOFT_PURPLE)
                cornerRadius = dp(16).toFloat()
            }
        }
        val codeView = label("—", 32f, LIME, bold = true).apply {
            gravity = Gravity.CENTER
            letterSpacing = 0.18f
        }
        val detail = label("Choisissez la marque, puis créez le code.", 12f, MUTED).apply { gravity = Gravity.CENTER }
        plate.addView(codeView)
        plate.addView(detail.withMargin(top = 6))
        ticket.addView(plate, fullWidth().also { it.topMargin = dp(14) })
        val button = actionButton("Créer le code") {}
        val copy = secondaryButton("Copier le code") {}.apply { visibility = View.GONE }
        var shareCode = ""
        fun copyCode() {
            if (shareCode.isBlank()) return
            val clipboard = getSystemService(Context.CLIPBOARD_SERVICE) as android.content.ClipboardManager
            clipboard.setPrimaryClip(android.content.ClipData.newPlainText("Code bookmaker", shareCode))
            Toast.makeText(this, "Code copié : $shareCode", Toast.LENGTH_LONG).show()
        }
        button.setOnClickListener {
            val choice = chosen
            button.isEnabled = false
            copy.visibility = View.GONE
            request("Création du code…", longRunning = true, task = { create(choice) }) { result ->
                button.isEnabled = true
                button.text = "Recréer le code"
                val json = result.jsonOrNull()
                if (!result.ok || json == null || !json.optBoolean("success")) {
                    val fallback = if (result.status == 429) {
                        "Trop de demandes. Patientez une minute avant de recréer un code."
                    } else {
                        "Le bookmaker n’a pas renvoyé de code."
                    }
                    shareCode = ""
                    codeView.text = "—"
                    detail.setTextColor(WARN)
                    detail.text = result.errorMessage(fallback)
                    return@request
                }
                shareCode = json.optString("code")
                val brandName = bookmakerLabel(json.optString("bookmaker").ifBlank { choice })
                codeView.text = shareCode
                detail.setTextColor(MUTED)
                detail.text = "$brandName · une sélection · partenaire ${json.optInt("partner")}"
                copy.visibility = View.VISIBLE
                copyCode()
            }
        }
        copy.setOnClickListener { copyCode() }
        ticket.addView(button, fullWidth().also { it.topMargin = dp(14) })
        ticket.addView(copy, fullWidth().also { it.topMargin = dp(8) })
        parent.addView(ticket, fullWidth().also { it.bottomMargin = dp(10) })
    }

    private fun addBookmakerCodePanel(parent: LinearLayout, couponCode: String) {
        addBookmakerCodePanel(parent) { choice ->
            api.post(
                "/api/coupon/${android.net.Uri.encode(couponCode)}/bookmaker-code",
                JSONObject().put("bookmaker", choice)
            )
        }
    }

    private fun addBookmakerCodePanel(
        parent: LinearLayout,
        title: String = "Code bookmaker",
        intro: String = "Même code que sur le site : à coller dans l’application 888starz, 1xBet, Coldbet, Paripesa ou Betwinner avant la fin des matchs.",
        create: (String) -> ApiResult
    ) {
        val bookmakers = listOf(
            "888starz" to "Code 888starz",
            "1xbet" to "Code 1xBet",
            "coldbet" to "Code Coldbet",
            "paripesa" to "Code Paripesa",
            "betwinner" to "Code Betwinner"
        )
        val box = cardColumn()
        box.addView(label(title, 14f, WHITE, bold = true))
        box.addView(label(intro, 12f, MUTED).withMargin(top = 4))
        box.addView(fieldLabel("Bookmaker"))
        val select = spinner(bookmakers.map { it.second }, "Choisir le bookmaker")
        box.addView(select, fullWidth())
        val codeView = label("", 28f, LIME, bold = true).apply {
            visibility = View.GONE
            letterSpacing = 0.12f
        }
        val detail = label("", 12f, MUTED).apply { visibility = View.GONE }
        val button = actionButton("Créer le code bookmaker") {}
        val copy = secondaryButton("Copier le code") {}.apply { visibility = View.GONE }
        var shareCode = ""
        fun copyCode() {
            if (shareCode.isBlank()) return
            val clipboard = getSystemService(Context.CLIPBOARD_SERVICE) as android.content.ClipboardManager
            clipboard.setPrimaryClip(android.content.ClipData.newPlainText("Code bookmaker", shareCode))
            Toast.makeText(this, "Code copié : $shareCode", Toast.LENGTH_LONG).show()
        }
        button.setOnClickListener {
            val choice = bookmakers.getOrNull(select.selectedItemPosition)?.first ?: "888starz"
            button.isEnabled = false
            copy.visibility = View.GONE
            request("Création du code…", longRunning = true, task = { create(choice) }) { result ->
                button.isEnabled = true
                button.text = "Recréer le code"
                val json = result.jsonOrNull()
                if (!result.ok || json == null || !json.optBoolean("success")) {
                    val fallback = if (result.status == 429) {
                        "Trop de demandes. Patientez une minute avant de recréer un code."
                    } else {
                        "Le bookmaker n’a pas renvoyé de code."
                    }
                    shareCode = ""
                    codeView.visibility = View.GONE
                    detail.visibility = View.VISIBLE
                    detail.setTextColor(WARN)
                    detail.text = result.errorMessage(fallback)
                    return@request
                }
                shareCode = json.optString("code")
                val count = json.optInt("matches_count")
                val brandName = bookmakerLabel(json.optString("bookmaker").ifBlank { choice })
                codeView.visibility = View.VISIBLE
                codeView.text = shareCode
                detail.visibility = View.VISIBLE
                detail.setTextColor(MUTED)
                detail.text = "$brandName · $count sélection" + (if (count > 1) "s" else "") +
                    "\nPartenaire ${json.optInt("partner")} · ${json.optString("host_used")}" +
                    "\nCollez ce code dans l’application avant la fin des matchs." +
                    (json.optString("price_warning")
                        .takeIf { it.isNotBlank() && it != "null" }
                        ?.let { "\n⚠️ $it" } ?: "")
                copy.visibility = View.VISIBLE
                copyCode()
            }
        }
        copy.setOnClickListener { copyCode() }
        box.addView(button, fullWidth().also { it.topMargin = dp(8) })
        box.addView(codeView, fullWidth().also { it.topMargin = dp(10) })
        box.addView(detail, fullWidth().also { it.topMargin = dp(4) })
        box.addView(copy, fullWidth().also { it.topMargin = dp(8) })
        parent.addView(box, fullWidth().also { it.topMargin = dp(8); it.bottomMargin = dp(8) })
    }

    private fun addCouponRetryActions() {
        val levels = listOf(70 to "Super Safe", 55 to "Safe", 40 to "Agressif")
        val current = lastCouponSettings.optInt("risk_threshold", 55)
        val next = levels.map { it.first }.filter { it < current }.maxOrNull()
        if (next != null) {
            val name = levels.first { it.first == next }.second
            content.addView(actionButton("Élargir le risque · $name (≥$next%)") {
                val payload = JSONObject(lastCouponSettings.toString()).put("risk_threshold", next)
                lastCouponSettings = JSONObject(payload.toString())
                generateCoupon(payload)
            }, fullWidth().also { it.topMargin = dp(7) })
        }
        val count = lastCouponSettings.optInt("count", 1)
        if (count > 1) {
            content.addView(secondaryButton("Tenter avec ${count - 1} match" + if (count > 2) "s" else "") {
                val payload = JSONObject(lastCouponSettings.toString()).put("count", count - 1)
                lastCouponSettings = JSONObject(payload.toString())
                generateCoupon(payload)
            }, fullWidth().also { it.topMargin = dp(7) })
        }
    }

    /**
     * Fiche lisible rangée à côté de l'image, dans le dossier privé de l'app.
     * Elle ne quitte jamais le téléphone : l'écran galerie s'en sert pour
     * nommer, trier, chercher et agir sans relire le contenu de l'image.
     */
    private fun galleryMetaFile(image: File): File = File(image.parentFile, image.name + ".json")

    private fun readGalleryMeta(image: File): JSONObject {
        val file = galleryMetaFile(image)
        val raw = runCatching { if (file.isFile) file.readText() else "" }.getOrDefault("")
        return runCatching { JSONObject(raw) }.getOrDefault(JSONObject())
    }

    private fun writeGalleryMeta(image: File, meta: JSONObject) {
        runCatching { galleryMetaFile(image).writeText(meta.toString()) }
    }

    private fun buildGalleryMeta(coupon: JSONObject, prefix: String): JSONObject {
        val picks = coupon.optJSONArray("picks") ?: JSONArray()
        val first = picks.optJSONObject(0) ?: JSONObject()
        val legs = picks.length()
        val home = first.optString("home").takeIf { it.isNotBlank() && it != "null" }
        val away = first.optString("away").takeIf { it.isNotBlank() && it != "null" }
        val kind = when {
            prefix == "prediction" -> "prediction"
            prefix == "capture" -> "capture"
            prefix == "match" || coupon.optString("document_kind") == "match" -> "match"
            else -> "coupon"
        }
        val title = when {
            home != null && away != null && legs > 1 -> "$home – $away · +${legs - 1}"
            home != null && away != null -> "$home – $away"
            home != null -> home
            else -> "Image du ${java.text.SimpleDateFormat("dd/MM/yyyy", java.util.Locale.FRENCH).format(java.util.Date())}"
        }
        val league = first.optString("league").takeIf { it.isNotBlank() && it != "null" }
        val market = first.optString("market").takeIf { it.isNotBlank() && it != "null" }
        val selection = first.optString("selection").takeIf { it.isNotBlank() && it != "null" }
        val subtitle = mutableListOf<String>()
        league?.let(subtitle::add)
        if (market != null) subtitle.add(if (selection != null) "$market — $selection" else market)
        val code = coupon.optString("coupon_code").takeIf { it.isNotBlank() && it != "null" }
        val matchId = first.optString("match_id").takeIf { it.isNotBlank() && it != "null" }
            ?: coupon.optString("_match_id").takeIf { it.isNotBlank() && it != "null" }
        val meta = JSONObject()
            .put("kind", kind)
            .put("title", title)
            .put("subtitle", subtitle.joinToString(" · "))
            .put("league", league ?: "")
            .put("market", market ?: "")
            .put("selection", selection ?: "")
            .put("match_id", matchId ?: "")
            .put("coupon_code", code ?: "")
            .put("legs", legs)
            .put("created_at", System.currentTimeMillis())
        coupon.optJSONObject("_replay")?.let { meta.put("filters", JSONObject(it.toString())) }
        return meta
    }

    private fun saveCouponImage(coupon: JSONObject, prefix: String = "coupon") {
        request("Création et sauvegarde de l’image…", {
            val bitmap = CouponImageRenderer.render(coupon, couponLogoBitmaps(coupon))
            val gallery = File(filesDir, "gallery")
            if (!gallery.exists() && !gallery.mkdirs()) throw IllegalStateException("Impossible de créer la galerie interne.")
            val name = "${prefix}_${System.currentTimeMillis()}.png"
            val file = File(gallery, name)
            FileOutputStream(file).use { output ->
                if (!bitmap.compress(android.graphics.Bitmap.CompressFormat.PNG, 100, output)) {
                    throw IllegalStateException("L’image n’a pas pu être enregistrée.")
                }
            }
            writeGalleryMeta(file, buildGalleryMeta(coupon, prefix))
            bitmap.recycle()
            ApiResult(true, 200, file.absolutePath)
        }) { result ->
            if (result.ok) {
                val file = File(result.body)
                val exported = exportToPhoneGallery(file)
                Toast.makeText(this, if (exported != null) "Image enregistrée dans ORACXPRED et dans la galerie du téléphone." else "Image enregistrée dans la galerie ORACXPRED.", Toast.LENGTH_LONG).show()
                showGallery()
            } else {
                content.addView(messageCard(result.errorMessage("Impossible d’enregistrer l’image.")))
            }
        }
    }

    private fun saveCurrentContentImage(prefix: String) {
        content.post {
            val width = content.width.coerceAtLeast(dp(320))
            val height = content.height.coerceAtLeast(dp(400))
            val bitmap = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888)
            Canvas(bitmap).apply { drawColor(NAVY); content.draw(this) }
            val gallery = File(filesDir, "gallery")
            if (!gallery.exists()) gallery.mkdirs()
            val file = File(gallery, "${prefix}_${System.currentTimeMillis()}.png")
            runCatching { FileOutputStream(file).use { bitmap.compress(android.graphics.Bitmap.CompressFormat.PNG, 100, it) }; bitmap.recycle() }
                .onSuccess {
                    // Une capture n'a pas de données structurées : la fiche dit
                    // seulement de quoi il s'agit, pour ne pas la confondre avec
                    // une image de coupon dans la galerie.
                    writeGalleryMeta(file, JSONObject()
                        .put("kind", "capture")
                        .put("title", if (prefix == "prediction") "Prédiction" else "Image de l’écran")
                        .put("subtitle", "Capture d’écran")
                        .put("created_at", System.currentTimeMillis()))
                    val exported = exportToPhoneGallery(file); Toast.makeText(this, if (exported != null) "Prédiction exportée dans la galerie du téléphone." else "Prédiction enregistrée dans ORACXPRED.", Toast.LENGTH_LONG).show(); showGallery()
                }
                .onFailure { bitmap.recycle(); Toast.makeText(this, "Impossible de créer l’image.", Toast.LENGTH_LONG).show() }
        }
    }

    private fun findPhoneGalleryCopy(file: File): Uri? = runCatching {
        val selection = if (Build.VERSION.SDK_INT >= 29) {
            "${MediaStore.Images.Media.DISPLAY_NAME}=? AND ${MediaStore.Images.Media.RELATIVE_PATH} LIKE ?"
        } else {
            "${MediaStore.Images.Media.DISPLAY_NAME}=?"
        }
        val args = if (Build.VERSION.SDK_INT >= 29) arrayOf(file.name, "Pictures/ORACXPRED%") else arrayOf(file.name)
        contentResolver.query(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, arrayOf(MediaStore.Images.Media._ID), selection, args, null)?.use { cursor ->
            if (cursor.moveToFirst()) ContentUris.withAppendedId(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, cursor.getLong(0)) else null
        }
    }.getOrNull()

    private fun exportToPhoneGallery(file: File): Uri? {
        if (!file.exists()) return null
        findPhoneGalleryCopy(file)?.let { return it }
        return runCatching {
            val values = ContentValues().apply {
                put(MediaStore.Images.Media.DISPLAY_NAME, file.name)
                put(MediaStore.Images.Media.MIME_TYPE, "image/png")
                if (Build.VERSION.SDK_INT >= 29) {
                    put(MediaStore.Images.Media.RELATIVE_PATH, "Pictures/ORACXPRED")
                    put(MediaStore.Images.Media.IS_PENDING, 1)
                }
            }
            val uri = contentResolver.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, values) ?: return@runCatching null
            contentResolver.openOutputStream(uri)?.use { output -> file.inputStream().use { it.copyTo(output) } }
                ?: throw IllegalStateException("Galerie indisponible")
            if (Build.VERSION.SDK_INT >= 29) contentResolver.update(uri, ContentValues().apply { put(MediaStore.Images.Media.IS_PENDING, 0) }, null, null)
            uri
        }.getOrNull()
    }

    private fun saveImageToPhoneGallery(file: File) {
        if (Build.VERSION.SDK_INT < 29 && checkSelfPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE) != PackageManager.PERMISSION_GRANTED) {
            pendingGallerySave = file
            requestPermissions(arrayOf(Manifest.permission.WRITE_EXTERNAL_STORAGE), REQUEST_SAVE_GALLERY)
            return
        }
        if (findPhoneGalleryCopy(file) != null) {
            Toast.makeText(this, "Cette image est déjà dans la galerie du téléphone.", Toast.LENGTH_SHORT).show()
            return
        }
        val uri = exportToPhoneGallery(file)
        Toast.makeText(
            this,
            if (uri != null) "Image enregistrée dans la galerie du téléphone." else "Impossible d’enregistrer l’image dans la galerie du téléphone.",
            Toast.LENGTH_LONG
        ).show()
    }

    private fun shareImage(file: File) {
        val uri = exportToPhoneGallery(file)
        if (uri == null) { Toast.makeText(this, "Impossible d’exporter cette image.", Toast.LENGTH_LONG).show(); return }
        val intent = Intent(Intent.ACTION_SEND).apply {
            type = "image/png"
            putExtra(Intent.EXTRA_STREAM, uri)
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }
        startActivity(Intent.createChooser(intent, "Partager l’image"))
    }

    private fun couponLogoBitmaps(coupon: JSONObject): Map<String, android.graphics.Bitmap> {
        val result = HashMap<String, android.graphics.Bitmap>()
        val pending = LinkedHashMap<String, List<String>>()

        fun cachedLogo(url: String): android.graphics.Bitmap? {
            logoCache.get(url)?.let { return it }
            val disk = logoDiskFile(url)
            if (!disk.isFile) return null
            return BitmapFactory.decodeFile(disk.absolutePath)?.also { logoCache.put(url, it) }
        }

        fun addLogo(outputKey: String, urls: List<String>) {
            val candidates = urls.map { it.trim() }
                .filter { it.isNotBlank() && it != "null" }
                .distinct()
            if (candidates.isEmpty()) return
            for (url in candidates) {
                cachedLogo(url)?.let {
                    result[outputKey] = it
                    return
                }
            }
            pending[outputKey] = candidates
        }

        val picks = coupon.optJSONArray("picks") ?: JSONArray()
        for (i in 0 until picks.length()) {
            val pick = picks.optJSONObject(i) ?: continue
            addLogo("league_logo:$i", listOf(pick.optString("league_logo")))
            addLogo("home_logo:$i", listOf(pick.optString("home_logo"), pick.optString("home_logo_fallback")))
            addLogo("away_logo:$i", listOf(pick.optString("away_logo"), pick.optString("away_logo_fallback")))
        }
        // La signature officielle du site accompagne toutes les images.
        addLogo("signature", listOf("$SERVER_ORIGIN/static/assets/oracxpred-profile-logo.svg"))

        val jobs = pending.entries.map { entry ->
            java.util.concurrent.Callable {
                entry.key to entry.value.firstNotNullOfOrNull { url ->
                    downloadLogo(url)?.also { bitmap ->
                        logoCache.put(url, bitmap)
                        runCatching {
                            val disk = logoDiskFile(url)
                            disk.parentFile?.mkdirs()
                            FileOutputStream(disk).use { output ->
                                bitmap.compress(android.graphics.Bitmap.CompressFormat.PNG, 92, output)
                            }
                        }
                    }
                }
            }
        }
        runCatching { logoExecutor.invokeAll(jobs, 12, TimeUnit.SECONDS) }.getOrNull()?.forEach { future ->
            runCatching { future.get() }.getOrNull()?.let { (key, bitmap) ->
                if (bitmap != null) result[key] = bitmap
            }
        }
        return result
    }

    private data class GalleryEntry(val file: File, val meta: JSONObject)

    private fun galleryEntries(): List<GalleryEntry> {
        val gallery = File(filesDir, "gallery")
        return gallery.listFiles { file -> file.isFile && file.extension.equals("png", true) }
            ?.sortedByDescending { it.lastModified() }
            ?.map { GalleryEntry(it, readGalleryMeta(it)) }
            .orEmpty()
    }

    private fun galleryMetaText(meta: JSONObject): String = listOf(
        meta.optString("title"), meta.optString("subtitle"), meta.optString("league"),
        meta.optString("market"), meta.optString("selection"), meta.optString("coupon_code")
    ).joinToString(" ").lowercase(java.util.Locale.FRENCH)

    private fun galleryDayLabel(date: java.util.Date): String {
        val day = java.util.Calendar.getInstance().apply { time = date }
        fun sameDay(offset: Int): Boolean {
            val other = java.util.Calendar.getInstance().apply { add(java.util.Calendar.DAY_OF_YEAR, offset) }
            return day.get(java.util.Calendar.YEAR) == other.get(java.util.Calendar.YEAR) &&
                day.get(java.util.Calendar.DAY_OF_YEAR) == other.get(java.util.Calendar.DAY_OF_YEAR)
        }
        if (sameDay(0)) return "Aujourd’hui"
        if (sameDay(-1)) return "Hier"
        val raw = java.text.SimpleDateFormat("EEEE d MMMM yyyy", java.util.Locale.FRENCH).format(date)
        return raw.replaceFirstChar { it.uppercaseChar() }
    }

    private fun galleryStatusChip(status: String?): TextView? {
        if (status.isNullOrBlank()) return null
        val color = when (status) {
            "won", "half_won" -> LIME
            "lost", "half_lost", "review_required" -> WARN
            "void", "pending", "unverifiable", "unknown" -> MUTED
            else -> MUTED
        }
        return label(trackingStatusLabel(status), 10f, color, bold = true).apply {
            setPadding(dp(9), dp(5), dp(9), dp(5))
            background = pillBackground(SOFT_PURPLE)
        }
    }

    /** Aperçu réduit : décoder l'image entière pour chaque vignette saturait la mémoire. */
    private fun galleryPreview(file: File, targetPx: Int): Bitmap? {
        val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeFile(file.absolutePath, bounds)
        var sample = 1
        while (bounds.outWidth / (sample * 2) >= targetPx && bounds.outHeight / (sample * 2) >= targetPx) {
            sample *= 2
        }
        return BitmapFactory.decodeFile(file.absolutePath, BitmapFactory.Options().apply { inSampleSize = sample })
    }

    private fun confirmGalleryDelete(file: File) {
        AlertDialog.Builder(this)
            .setTitle("Supprimer l’image ?")
            .setMessage("Cette image et sa fiche seront retirées de la galerie interne de l’application. La copie déjà enregistrée dans le téléphone, si elle existe, n’est pas touchée.")
            .setNegativeButton("Annuler", null)
            .setPositiveButton("Supprimer") { _, _ -> deleteGalleryImage(file) }
            .show()
    }

    private fun deleteGalleryImage(file: File) {
        runCatching { galleryMetaFile(file).delete() }
        file.delete()
        showGallery()
    }

    private fun openGalleryMatch(matchId: String) {
        if (matchId.isBlank()) return
        val cached = feedCache?.let { array ->
            (0 until array.length()).mapNotNull { array.optJSONObject(it) }
                .firstOrNull { it.optString("I") == matchId }
        }
        val match = cached ?: findCurrentMatch(matchId)
        if (match != null) {
            showMatchDetail(match)
            return
        }
        runCatching { startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("$SERVER_ORIGIN/match/$matchId"))) }
            .onFailure {
                Toast.makeText(this, "Ce match n’est plus dans le flux et la page n’a pas pu s’ouvrir.", Toast.LENGTH_LONG).show()
            }
    }

    private fun replayGalleryFilters(filters: JSONObject) {
        if (filters.optString("world") != "sega" && !hasSession()) {
            showLogin("Connectez-vous pour générer un coupon avec ces filtres.")
            return
        }
        lastCouponSettings = JSONObject(filters.toString())
        showCouponForm()
        Toast.makeText(this, "Filtres repris depuis la galerie. Vérifiez-les, puis générez.", Toast.LENGTH_LONG).show()
    }

    private fun galleryCard(entry: GalleryEntry, statuses: Map<String, String>): View {
        val file = entry.file
        val meta = entry.meta
        val card = cardColumn()
        val code = meta.optString("coupon_code")
        val matchId = meta.optString("match_id")
        val title = meta.optString("title").ifBlank { file.nameWithoutExtension.replace('_', ' ') }
        val header = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        header.addView(label(title, 14f, WHITE, bold = true), LinearLayout.LayoutParams(0, -2, 1f))
        galleryStatusChip(statuses[code])?.let { header.addView(it) }
        card.addView(header)
        val subtitle = meta.optString("subtitle")
        val whenText = java.text.SimpleDateFormat("dd/MM/yyyy · HH:mm", java.util.Locale.getDefault())
            .format(java.util.Date(file.lastModified()))
        card.addView(label(listOf(subtitle, whenText).filter(String::isNotBlank).joinToString(" · "), 11f, MUTED)
            .withMargin(top = 4))
        galleryPreview(file, dp(210))?.let { bitmap ->
            val preview = ImageView(this).apply {
                setImageBitmap(bitmap)
                adjustViewBounds = true
                scaleType = ImageView.ScaleType.FIT_CENTER
                contentDescription = "Aperçu de $title. Touchez pour agrandir, appui long pour supprimer."
                setOnClickListener { showImage(file) }
                setOnLongClickListener { confirmGalleryDelete(file); true }
            }
            val previewHeight = if (resources.configuration.orientation == Configuration.ORIENTATION_LANDSCAPE) dp(150) else dp(210)
            card.addView(preview, LinearLayout.LayoutParams(-1, previewHeight).also { it.topMargin = dp(10) })
        }
        val filters = meta.optJSONObject("filters")
        val canFollowCoupon = code.isNotBlank() && hasSession()
        // Un coupon de plusieurs jambes n'a pas « un » match : la fiche n'en
        // ouvre qu'un, l'intitulé doit le dire au lieu de promettre l'ensemble.
        val multiLeg = meta.optInt("legs", 1) > 1
        val matchTitle = if (multiLeg) "Voir le 1er match" else "Voir le match"
        val matchSubtitle = if (multiLeg) "Cotes et informations de la première jambe" else "Cotes et informations du match"
        when {
            canFollowCoupon -> card.addView(actionButton("Ouvrir mes coupons") { showHistory() }, fullWidth().also { it.topMargin = dp(10) })
            matchId.isNotBlank() -> card.addView(actionButton(matchTitle) { openGalleryMatch(matchId) }, fullWidth().also { it.topMargin = dp(10) })
        }
        val rows = mutableListOf<View>()
        if (canFollowCoupon && matchId.isNotBlank()) {
            rows.add(menuRow(R.drawable.ic_eye, matchTitle, matchSubtitle) { openGalleryMatch(matchId) })
        }
        if (filters != null && filters.length() > 0) {
            rows.add(menuRow(R.drawable.ic_filter, "Rejouer ces filtres", "Pré-remplir le coupon avec les réglages enregistrés") {
                replayGalleryFilters(filters)
            })
        }
        rows.add(menuRow(R.drawable.ic_image, "Enregistrer dans le téléphone", "Copier l’image dans Photos/ORACXPRED") {
            saveImageToPhoneGallery(file)
        })
        rows.add(menuRow(R.drawable.ic_code, "Exporter et partager", "Envoyer l’image par une autre application") {
            shareImage(file)
        })
        card.addView(actionGroup(rows), fullWidth().also { it.topMargin = if (rows.isNotEmpty()) dp(6) else 0 })
        return card
    }

    private fun showGallery(search: String = "") {
        noteScreen("gallery") { showGallery() }
        clearContent()
        sectionTitle("Ma galerie", "Images enregistrées dans l’espace privé de cette application")
        val entries = galleryEntries()
        if (entries.isEmpty()) {
            content.addView(messageCard("Votre galerie est vide. Après avoir créé un coupon, choisissez « Télécharger l’image dans ma galerie »."))
            return
        }
        val statuses = NotificationStore(this).couponStatuses()
        val searchField = inputField().apply {
            hint = "Rechercher une équipe, une ligue, un marché ou un code"
            setText(search)
            setSingleLine()
            contentDescription = "Rechercher dans la galerie"
        }
        content.addView(searchField, fullWidth().also { it.bottomMargin = dp(8) })
        val countLabel = label("", 12f, MUTED)
        content.addView(countLabel, fullWidth().also { it.bottomMargin = dp(8) })
        val listHost = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        content.addView(listHost, fullWidth())

        fun render(query: String) {
            listHost.removeAllViews()
            val needle = query.trim().lowercase(java.util.Locale.FRENCH)
            val visible = entries.filter {
                needle.isEmpty() || galleryMetaText(it.meta).contains(needle) ||
                    it.file.nameWithoutExtension.replace('_', ' ').lowercase(java.util.Locale.FRENCH).contains(needle)
            }
            countLabel.text = when {
                needle.isEmpty() -> "${entries.size} image${if (entries.size > 1) "s" else ""}"
                visible.isEmpty() -> "Aucune image ne correspond à « $query »"
                else -> "${visible.size} image${if (visible.size > 1) "s" else ""} sur ${entries.size}"
            }
            if (visible.isEmpty()) {
                listHost.addView(messageCard("Essayez un nom d’équipe, une ligue ou le code d’un coupon."),
                    fullWidth().also { it.topMargin = dp(8) })
                return
            }
            var lastDay = ""
            var firstHeader = true
            for (entry in visible) {
                val day = galleryDayLabel(java.util.Date(entry.file.lastModified()))
                if (day != lastDay) {
                    lastDay = day
                    listHost.addView(label(day, 13f, LIME, bold = true)
                        .withMargin(top = if (firstHeader) 2 else 14, bottom = 6))
                    firstHeader = false
                }
                listHost.addView(galleryCard(entry, statuses), fullWidth().also { it.bottomMargin = dp(12) })
            }
        }
        render(search)
        searchField.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) = Unit
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) = Unit
            override fun afterTextChanged(s: Editable?) { render(s?.toString().orEmpty()) }
        })
        content.addView(label("Chaque nouvelle image garde sa fiche : équipes, ligue, marché, date et code du coupon. Les images antérieures à cette version restent datées. Les images restent dans l’espace privé ORACXPRED jusqu’à leur export.", 11f, MUTED).withMargin(top = 4))
    }

    /** Image entière pour la visionneuse : au-delà de 2560 px de côté le
     *  pincement n'apporte plus de netteté visible, seulement de la mémoire. */
    private fun decodeGalleryImage(file: File): Bitmap? {
        val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeFile(file.absolutePath, bounds)
        var sample = 1
        while (bounds.outWidth / sample > 2560 || bounds.outHeight / sample > 2560) sample *= 2
        return BitmapFactory.decodeFile(file.absolutePath, BitmapFactory.Options().apply { inSampleSize = sample })
    }

    /**
     * Visionneuse plein écran de la galerie. La boîte de dialogue système
     * réduisait l'image d'un coupon à la largeur du cadre : les cotes, les
     * jambes et le total devenaient illisibles, et rien ne permettait
     * d'agrandir. Ici l'image occupe l'écran, se pince pour zoomer, glisse
     * vers l'image voisine et se referme d'un geste vers le bas.
     */
    private fun showImage(file: File) {
        val entries = galleryEntries().ifEmpty { listOf(GalleryEntry(file, readGalleryMeta(file))) }
        var index = entries.indexOfFirst { it.file.absolutePath == file.absolutePath }.let { if (it < 0) 0 else it }
        var hintToken = 0

        val dialog = Dialog(this, R.style.Theme_ORACXPRED_BottomSheet)
        val root = FrameLayout(this).apply { setBackgroundColor(NAVY) }
        val picture = ZoomableGalleryImage(this)
        root.addView(picture, FrameLayout.LayoutParams(-1, -1))

        val title = label("", 13f, WHITE, bold = true).apply {
            maxLines = 1
            ellipsize = android.text.TextUtils.TruncateAt.END
        }
        val counter = label("", 11f, MUTED, bold = true)
        val close = TextView(this).apply {
            text = "×"
            textSize = 26f
            setTextColor(WHITE)
            gravity = Gravity.CENTER
            contentDescription = "Fermer l’image"
            setOnClickListener { dialog.dismiss() }
        }
        val topBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(6), dp(8), dp(12), dp(8))
            setBackgroundColor(PANEL)
        }
        topBar.addView(close, LinearLayout.LayoutParams(dp(46), dp(46)))
        val titles = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        titles.addView(title)
        titles.addView(counter)
        topBar.addView(titles, LinearLayout.LayoutParams(0, -2, 1f))
        root.addView(topBar, FrameLayout.LayoutParams(-1, -2).apply { gravity = Gravity.TOP })

        val hint = label("", 11f, ACCENT_DARK).apply {
            gravity = Gravity.CENTER
            setPadding(dp(14), dp(7), dp(14), dp(7))
            background = pillBackground(SOFT_PURPLE)
        }
        root.addView(hint, FrameLayout.LayoutParams(-2, -2).apply {
            gravity = Gravity.CENTER_HORIZONTAL or Gravity.BOTTOM
            bottomMargin = dp(88)
        })

        fun barButton(text: String, primary: Boolean, action: () -> Unit): Button =
            (if (primary) actionButton(text, action) else secondaryButton(text, action)).apply { textSize = 13f }

        val bottom = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
            setPadding(dp(10), dp(8), dp(10), dp(18))
            setBackgroundColor(PANEL)
        }
        bottom.addView(barButton("Enregistrer", true) { saveImageToPhoneGallery(entries[index].file) },
            LinearLayout.LayoutParams(0, dp(46), 1f).apply { rightMargin = dp(5) })
        bottom.addView(barButton("Partager", false) { shareImage(entries[index].file) },
            LinearLayout.LayoutParams(0, dp(46), 1f).apply { leftMargin = dp(5); rightMargin = dp(5) })
        bottom.addView(barButton("Supprimer", false) {
            confirmGalleryDelete(entries[index].file)
            dialog.dismiss()
        }, LinearLayout.LayoutParams(0, dp(46), 1f).apply { leftMargin = dp(5) })
        root.addView(bottom, FrameLayout.LayoutParams(-1, -2).apply { gravity = Gravity.BOTTOM })

        fun render() {
            val entry = entries[index]
            picture.resetZoom()
            picture.setImageBitmap(decodeGalleryImage(entry.file))
            title.text = entry.meta.optString("title").ifBlank { entry.file.nameWithoutExtension.replace('_', ' ') }
            counter.text = "${index + 1} / ${entries.size}"
            hint.text = if (entries.size > 1) "Glissez pour changer d’image · Pincez pour agrandir" else "Pincez pour agrandir"
            hint.alpha = 0f
            hint.visibility = View.VISIBLE
            hint.animate().alpha(1f).setDuration(220).start()
            // Un changement d'image reprogramme l'effacement : l'ancien minuteur
            // ne doit pas masquer l'indication de la nouvelle image.
            hintToken += 1
            val token = hintToken
            hint.postDelayed({
                if (hintToken == token) hint.animate().alpha(0f).setDuration(500)
                    .withEndAction { hint.visibility = View.GONE }.start()
            }, 3400)
        }

        picture.onSwipe = { step ->
            if (entries.size > 1) {
                index = (index + step + entries.size) % entries.size
                render()
            }
        }
        picture.onDismissSwipe = { dialog.dismiss() }
        render()

        dialog.setContentView(root)
        dialog.setOnShowListener {
            dialog.window?.apply {
                setLayout(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
                setBackgroundDrawable(ColorDrawable(NAVY))
                addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            }
        }
        dialog.show()
    }

    /** Image de la galerie : pincement 1× à 5×, double appui pour alterner,
     *  glissement horizontal à l'échelle 1 pour l'image suivante. */
    private inner class ZoomableGalleryImage(context: Context) : ImageView(context) {
        private var zoom = 1f
        private var lastX = 0f
        private var lastY = 0f
        private var downX = 0f
        private var downY = 0f
        var onSwipe: ((Int) -> Unit)? = null
        var onDismissSwipe: (() -> Unit)? = null

        private val scaleDetector = ScaleGestureDetector(context, object : ScaleGestureDetector.SimpleOnScaleGestureListener() {
            override fun onScale(detector: ScaleGestureDetector): Boolean {
                zoom = (zoom * detector.scaleFactor).coerceIn(1f, 5f)
                scaleX = zoom
                scaleY = zoom
                clamp()
                return true
            }
        })

        private val tapDetector = GestureDetector(context, object : GestureDetector.SimpleOnGestureListener() {
            override fun onDoubleTap(e: MotionEvent): Boolean {
                zoom = if (zoom > 1.05f) 1f else 2.5f
                scaleX = zoom
                scaleY = zoom
                clamp()
                return true
            }
        })

        init {
            scaleType = ImageView.ScaleType.FIT_CENTER
            setBackgroundColor(NAVY)
            isClickable = true
            contentDescription = "Image de la galerie, pincez pour agrandir"
        }

        fun resetZoom() {
            zoom = 1f
            scaleX = 1f
            scaleY = 1f
            translationX = 0f
            translationY = 0f
        }

        private fun clamp() {
            if (zoom <= 1.01f) {
                translationX = 0f
                translationY = 0f
                return
            }
            val maxX = width * (zoom - 1f) / 2f
            val maxY = height * (zoom - 1f) / 2f
            translationX = translationX.coerceIn(-maxX, maxX)
            translationY = translationY.coerceIn(-maxY, maxY)
        }

        override fun onTouchEvent(event: MotionEvent): Boolean {
            scaleDetector.onTouchEvent(event)
            tapDetector.onTouchEvent(event)
            when (event.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    lastX = event.x
                    lastY = event.y
                    downX = event.x
                    downY = event.y
                    parent?.requestDisallowInterceptTouchEvent(true)
                }
                MotionEvent.ACTION_POINTER_DOWN, MotionEvent.ACTION_POINTER_UP -> {
                    lastX = event.x
                    lastY = event.y
                }
                MotionEvent.ACTION_MOVE -> {
                    if (!scaleDetector.isInProgress && zoom > 1.01f && event.pointerCount == 1) {
                        translationX += event.x - lastX
                        translationY += event.y - lastY
                        clamp()
                    }
                    lastX = event.x
                    lastY = event.y
                }
                MotionEvent.ACTION_UP -> {
                    val dx = event.x - downX
                    val dy = event.y - downY
                    if (zoom <= 1.01f) {
                        if (Math.abs(dx) > dp(56) && Math.abs(dx) > Math.abs(dy)) {
                            onSwipe?.invoke(if (dx < 0) 1 else -1)
                        } else if (dy > dp(90) && Math.abs(dy) > Math.abs(dx)) {
                            onDismissSwipe?.invoke()
                        }
                    }
                }
            }
            return true
        }
    }

    private fun showHistory(page: Int = 1, fromDate: String = "", toDate: String = "") {
        noteScreen("history") { showHistory(page, fromDate, toDate) }
        updateNavActive("profile")
        if (!hasSession()) {
            showLogin("Connectez-vous pour voir vos coupons sauvegardés.")
            return
        }
        clearContent()
        sectionTitle("Historique", "Coupons et statut des pronostics")
        request("Chargement de votre historique…", { api.get("/api/coupon/history?page=$page&per_page=10") }) { result ->
            clearContent()
            sectionTitle("Historique", "Coupons et statut des pronostics")
            val json = result.jsonOrNull()
            if (!result.ok || json == null || !json.optBoolean("success")) {
                content.addView(messageCard(json?.optString("error") ?: result.errorMessage("Impossible de charger l’historique.")))
                return@request
            }
            val start = inputField().apply { hint = "Du · AAAA-MM-JJ"; setText(fromDate); setSingleLine() }
            val end = inputField().apply { hint = "Au · AAAA-MM-JJ"; setText(toDate); setSingleLine() }
            val dates = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; addView(start, LinearLayout.LayoutParams(0, dp(48), 1f)); addView(end, LinearLayout.LayoutParams(0, dp(48), 1f).apply { leftMargin = dp(8) }) }
            content.addView(dates, fullWidth().also { it.bottomMargin = dp(8) })
            content.addView(secondaryButton("Exporter le bilan CSV de la période") {
                val from = start.text.toString().trim(); val to = end.text.toString().trim()
                val query = listOfNotNull(from.takeIf(String::isNotBlank)?.let { "from=${java.net.URLEncoder.encode(it, "UTF-8")}" }, to.takeIf(String::isNotBlank)?.let { "to=${java.net.URLEncoder.encode(it, "UTF-8")}" }).joinToString("&")
                request("Téléchargement du bilan CSV…", { api.get("/api/coupon/history/export.csv" + if (query.isBlank()) "" else "?$query") }) { export ->
                    if (export.ok && export.body.isNotBlank()) createExport("oracxpred-historique-coupons.csv", "text/csv", export.body)
                    else Toast.makeText(this, export.errorMessage("Export impossible. Vérifiez les dates au format AAAA-MM-JJ."), Toast.LENGTH_LONG).show()
                }
            }, fullWidth().also { it.bottomMargin = dp(12) })
            val coupons = json.optJSONArray("coupons") ?: JSONArray()
            if (coupons.length() == 0) content.addView(messageCard("Aucun coupon enregistré."))
            for (i in 0 until coupons.length()) {
                val coupon = coupons.optJSONObject(i) ?: continue
                val card = cardColumn()
                card.addView(label(coupon.optString("code", "Coupon") + " · " + trackingStatusLabel(coupon.optString("status", "pending")), 14f, LIME, bold = true))
                card.addView(label("${coupon.optInt("match_count", 0)} match(s) · ${coupon.optString("market", "")} · créé le ${isoUtcDate(coupon.optString("created_at"))}", 13f, WHITE).withMargin(top = 7))
                val picks = coupon.optJSONArray("picks") ?: JSONArray()
                for (j in 0 until picks.length()) {
                    val pick = picks.optJSONObject(j) ?: continue
                    val probability = pick.optDouble("probability", Double.NaN)
                    val probabilityLabel = if (probability.isNaN() || probability <= 0.0) "—" else String.format(java.util.Locale.US, "%.1f", probability * 100)
                    val logos = pick.optJSONObject("logos_snapshot") ?: JSONObject()
                    val teams = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL; setPadding(0, dp(8), 0, 0) }
                    teams.addView(logoView(logos.optString("home_logo"), pick.optString("home"), 32), LinearLayout.LayoutParams(dp(32), dp(32)))
                    teams.addView(label(pick.optString("home"), 12f, WHITE, bold = true).apply { setPadding(dp(6), 0, dp(4), 0) }, LinearLayout.LayoutParams(0, -2, 1f))
                    teams.addView(label("vs", 10f, MUTED))
                    teams.addView(label(pick.optString("away"), 12f, WHITE, bold = true).apply { gravity = Gravity.RIGHT; setPadding(dp(4), 0, dp(6), 0) }, LinearLayout.LayoutParams(0, -2, 1f))
                    teams.addView(logoView(logos.optString("away_logo"), pick.optString("away"), 32), LinearLayout.LayoutParams(dp(32), dp(32)))
                    card.addView(teams)
                    card.addView(label("${pick.optString("home")} vs ${pick.optString("away")} · ${pick.optString("market")} — ${pick.optString("selection")}", 12f, WHITE).withMargin(top = 8))
                    card.addView(label("${trackingStatusLabel(pick.optString("status"))} · ${formatScore(pick)} · probabilité initiale $probabilityLabel% · juste ${jsonText(pick, "fair_odds")}", 11f, MUTED).withMargin(top = 4))
                    val timeline = pick.optJSONArray("timeline") ?: JSONArray()
                    if (timeline.length() > 0) card.addView(label("Chronologie · ${timeline.length()} relevé(s)", 10f, MUTED).withMargin(top = 3))
                }
                if (picks.length() > 0) {
                    val imageData = historicalCouponImageData(coupon)
                    card.addView(secondaryButton("Enregistrer l’image du bilan dans ma galerie") { saveCouponImage(imageData) }, fullWidth().also { it.topMargin = dp(8) })
                    card.addView(secondaryButton("Exporter ce coupon en PDF") { exportCouponPdf(coupon) }, fullWidth().also { it.topMargin = dp(6) })
                    val couponCode = coupon.optString("code")
                    if (coupon.optString("status", "pending") == "pending" && couponCode.isNotBlank() && couponCode != "null") {
                        addBookmakerCodePanel(card, couponCode)
                    }
                }
                content.addView(card, fullWidth().also { it.bottomMargin = dp(10) })
            }
            val pagination = json.optJSONObject("pagination") ?: JSONObject()
            val current = pagination.optInt("page", page); val pages = pagination.optInt("pages", 1)
            val nav = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER }
            nav.addView(secondaryButton("Précédent") { if (current > 1) showHistory(current - 1, fromDate, toDate) }.apply { isEnabled = current > 1 }, LinearLayout.LayoutParams(0, dp(48), 1f))
            nav.addView(label("Page $current / $pages", 12f, MUTED).apply { gravity = Gravity.CENTER }, LinearLayout.LayoutParams(dp(100), dp(48)))
            nav.addView(secondaryButton("Suivant") { if (current < pages) showHistory(current + 1, fromDate, toDate) }.apply { isEnabled = current < pages }, LinearLayout.LayoutParams(0, dp(48), 1f))
            content.addView(nav, fullWidth().also { it.topMargin = dp(4) })
        }
    }

    private fun historicalCouponImageData(coupon: JSONObject): JSONObject {
        val source = coupon.optJSONArray("picks") ?: JSONArray()
        val picks = JSONArray()
        for (i in 0 until source.length()) {
            val pick = source.optJSONObject(i) ?: continue
            val copy = JSONObject(pick.toString())
            val probability = pick.optDouble("probability", Double.NaN)
            copy.put("probability", if (probability.isNaN() || probability <= 0.0) "—" else String.format(java.util.Locale.US, "%.1f", probability * 100))
            copy.put("agreement", pick.optString("agreement", "—"))
            val logos = pick.optJSONObject("logos_snapshot") ?: JSONObject()
            if (!copy.has("home_logo")) copy.put("home_logo", logos.optString("home_logo"))
            if (!copy.has("away_logo")) copy.put("away_logo", logos.optString("away_logo"))
            if (!copy.has("league_logo")) copy.put("league_logo", logos.optString("league_logo"))
            picks.put(copy)
        }
        return JSONObject().put("coupon_code", coupon.optString("code")).put("total_odds", jsonText(coupon, "total_odds", "")).put("picks", picks)
    }

    private fun exportCouponPdf(coupon: JSONObject) {
        request("Création du PDF…", {
            val document = android.graphics.pdf.PdfDocument()
            val picks = coupon.optJSONArray("picks") ?: JSONArray()
            var pageNumber = 0
            var page: android.graphics.pdf.PdfDocument.Page? = null
            var canvas: android.graphics.Canvas? = null
            var y = 0f
            fun newPage() {
                page?.let { document.finishPage(it) }
                pageNumber++
                page = document.startPage(android.graphics.pdf.PdfDocument.PageInfo.Builder(595, 842, pageNumber).create())
                canvas = page!!.canvas
                canvas!!.drawColor(Color.WHITE)
                val heading = android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG).apply { color = Color.rgb(30, 38, 62); textSize = 22f; typeface = Typeface.DEFAULT_BOLD }
                val body = android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG).apply { color = Color.rgb(55, 65, 85); textSize = 12f }
                canvas!!.drawText("ORACXPRED · BILAN DU COUPON", 40f, 50f, heading)
                canvas!!.drawText("${coupon.optString("code")} · ${coupon.optString("market")} · ${trackingStatusLabel(coupon.optString("status"))}", 40f, 76f, body)
                canvas!!.drawText("Créé le ${coupon.optString("created_at")} · ${coupon.optInt("match_count")} match(s)", 40f, 96f, body)
                y = 132f
            }
            newPage()
            val paint = android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG).apply { color = Color.rgb(55, 65, 85); textSize = 12f }
            val bold = android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG).apply { color = Color.rgb(25, 32, 50); textSize = 14f; typeface = Typeface.DEFAULT_BOLD }
            for (i in 0 until picks.length()) {
                val pick = picks.optJSONObject(i) ?: continue
                if (y > 770f) newPage()
                canvas!!.drawText("${pick.optString("league")} · ${pick.optString("kickoff", "")}", 40f, y, paint)
                canvas!!.drawText("${pick.optString("home")} vs ${pick.optString("away")}", 40f, y + 20f, bold)
                canvas!!.drawText("${pick.optString("market")} — ${pick.optString("selection")} · ${trackingStatusLabel(pick.optString("status"))}", 40f, y + 39f, paint)
                val pdfProbability = pick.optDouble("probability", 0.0)
                canvas!!.drawText(
                    if (pdfProbability > 0) "Score ${jsonText(pick, "home_score")} : ${jsonText(pick, "away_score")} · probabilité ${String.format(java.util.Locale.US, "%.1f", pdfProbability * 100)}% · cote juste ${jsonText(pick, "fair_odds")}"
                    else "Score ${jsonText(pick, "home_score")} : ${jsonText(pick, "away_score")} · cote du flux ${jsonText(pick, "book_odds")} · moteur PES indisponible",
                    40f, y + 57f, paint)
                y += 78f
            }
            val bytes = ByteArrayOutputStream()
            document.finishPage(page!!)
            document.writeTo(bytes)
            document.close()
            ApiResult(true, 200, Base64.encodeToString(bytes.toByteArray(), Base64.NO_WRAP))
        }) { result ->
            if (!result.ok) { Toast.makeText(this, result.errorMessage("Échec de création du PDF."), Toast.LENGTH_LONG).show(); return@request }
            val bytes = Base64.decode(result.body, Base64.NO_WRAP)
            pendingPdfExport = "${coupon.optString("code", "coupon")}-bilan.pdf" to bytes
            val intent = Intent(Intent.ACTION_CREATE_DOCUMENT).apply { addCategory(Intent.CATEGORY_OPENABLE); type = "application/pdf"; putExtra(Intent.EXTRA_TITLE, pendingPdfExport!!.first) }
            @Suppress("DEPRECATION")
            startActivityForResult(intent, REQUEST_PDF_EXPORT)
        }
    }

    private fun showTracking(status: String = "all", league: String = "all") {
        updateNavActive("tracking")
        if (!hasSession()) { showLogin("Connectez-vous pour consulter votre suivi."); return }
        noteScreen("tracking") { showTracking(status, league) }
        clearContent()
        sectionTitle("Suivi automatique", "Résultats, historique des sélections et matchs suivis")
        val controls = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        controls.addView(actionButton("Actualiser le suivi") {
            request("Synchronisation du flux 888Starz…", { api.post("/api/public/hooks/sync-tracking", JSONObject()) }) { result ->
                if (!result.ok) Toast.makeText(this, result.errorMessage("Synchronisation impossible."), Toast.LENGTH_LONG).show()
                showTracking(status, league)
            }
        }, fullWidth().also { it.bottomMargin = dp(8) })
        controls.addView(secondaryButton("Exporter mon suivi en CSV") { loadTrackingCsv(status, league) }, fullWidth())
        content.addView(controls)
        request("Chargement des résultats suivis…", { api.get("/api/tracking/data?status=$status&league=${java.net.URLEncoder.encode(league, "UTF-8")}&limit=500") }) { result ->
            val json = result.jsonOrNull()
            if (!result.ok || json == null || !json.optBoolean("success")) {
                content.addView(messageCard(result.errorMessage("Le suivi est indisponible.")), fullWidth().also { it.topMargin = dp(12) })
                return@request
            }
            val stats = json.optJSONObject("stats") ?: JSONObject()
            val overview = cardColumn()
            overview.addView(label("${stats.optInt("total")} sélections · ${stats.optInt("won")} gagnées · ${stats.optInt("lost")} perdues", 15f, WHITE, bold = true))
            overview.addView(label("${stats.optInt("pending")} en attente · ${stats.optInt("void")} remboursées · ${stats.optInt("unknown")} à vérifier", 12f, MUTED).withMargin(top = 7))
            val halfWon = stats.optInt("half_won")
            val halfLost = stats.optInt("half_lost")
            val review = stats.optInt("review_required")
            val unverifiable = stats.optInt("unverifiable")
            if (halfWon + halfLost + review + unverifiable > 0) {
                overview.addView(label("$halfWon demi-gagnées · $halfLost demi-perdues · $review en revue · $unverifiable non vérifiables", 12f, MUTED).withMargin(top = 7))
            }
            overview.addView(label("Réussite ${String.format(java.util.Locale.US, "%.1f", stats.optDouble("win_rate") * 100)}% · Brier ${stats.opt("brier_score")?.toString() ?: "—"} · Cote moyenne ${String.format(java.util.Locale.US, "%.2f", stats.optDouble("avg_odds"))}", 12f, MUTED).withMargin(top = 7))
            content.addView(overview, fullWidth().also { it.topMargin = dp(12); it.bottomMargin = dp(12) })
            val leagueSummaries = json.optJSONArray("by_league") ?: JSONArray()
            if (leagueSummaries.length() > 0) {
                content.addView(label("BILAN PAR LIGUE", 12f, LIME, bold = true).withMargin(bottom = 7))
                for (i in 0 until leagueSummaries.length()) {
                    val leagueRow = leagueSummaries.optJSONObject(i) ?: continue
                    val rate = leagueRow.optDouble("win_rate", 0.0) * 100
                    val card = cardColumn()
                    card.addView(label(leagueRow.optString("league"), 14f, WHITE, bold = true))
                    card.addView(label("${leagueRow.optInt("total")} sélections · ${leagueRow.optInt("won")} gagnées · ${leagueRow.optInt("lost")} perdues · ${leagueRow.optInt("pending")} en attente · réussite ${String.format(java.util.Locale.US, "%.1f", rate)}%", 11f, MUTED).withMargin(top = 5))
                    val live = leagueRow.optJSONObject("live_match")
                    if (live != null) card.addView(label("En direct · ${live.optString("home")} ${live.optString("home_score")} : ${live.optString("away_score")} ${live.optString("away")}", 11f, LIME).withMargin(top = 4))
                    val next = leagueRow.optJSONObject("next_match")
                    if (next != null) card.addView(label("À venir · ${next.optString("home")} vs ${next.optString("away")} · ${isoUtcDate(next.optString("kickoff"))}", 11f, MUTED).withMargin(top = 4))
                    content.addView(card, fullWidth().also { it.bottomMargin = dp(7) })
                }
            }
            val leagues = json.optJSONArray("leagues") ?: JSONArray()
            if (leagues.length() > 0) {
                val leagueFilter = spinner(listOf("all") + (0 until leagues.length()).map { leagues.optString(it) }, "Filtrer par ligue")
                val statusFilter = spinner(listOf("all", "pending", "won", "lost", "void", "half_won", "half_lost", "unknown", "unverifiable", "review_required"), "Filtrer par statut")
                leagueFilter.setSelection((0 until leagueFilter.count).firstOrNull { leagueFilter.getItemAtPosition(it).toString() == league } ?: 0)
                statusFilter.setSelection((0 until statusFilter.count).firstOrNull { statusFilter.getItemAtPosition(it).toString() == status } ?: 0)
                if (isWideLayout && resources.configuration.fontScale <= 1.3f) {
                    val filterRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
                    filterRow.addView(leagueFilter, LinearLayout.LayoutParams(0, dp(52), 1f))
                    filterRow.addView(statusFilter, LinearLayout.LayoutParams(0, dp(52), 1f).apply { leftMargin = dp(8) })
                    content.addView(filterRow, fullWidth().also { it.topMargin = dp(8); it.bottomMargin = dp(8) })
                } else {
                    content.addView(leagueFilter, fullWidth().also { it.topMargin = dp(8) })
                    content.addView(statusFilter, fullWidth().also { it.topMargin = dp(6); it.bottomMargin = dp(8) })
                }
                val listener = object : android.widget.AdapterView.OnItemSelectedListener {
                    override fun onItemSelected(parent: android.widget.AdapterView<*>?, view: View?, position: Int, id: Long) {
                        val newLeague = leagueFilter.selectedItem.toString()
                        val newStatus = statusFilter.selectedItem.toString()
                        if (newLeague != league || newStatus != status) showTracking(newStatus, newLeague)
                    }
                    override fun onNothingSelected(parent: android.widget.AdapterView<*>?) = Unit
                }
                leagueFilter.onItemSelectedListener = listener
                statusFilter.onItemSelectedListener = listener
            }
            val followed = json.optJSONArray("followed_matches") ?: JSONArray()
            // La liste du serveur fait autorité : elle répare les suivis créés
            // depuis le site web et replanifie les alertes de coup d’envoi.
            NotificationScheduler.syncFollowedMatches(this, followed)
            NextMatchWidget.storeFromTracking(this, json)
            if (followed.length() > 0) {
                content.addView(label("MATCHS SUIVIS INDIVIDUELLEMENT", 12f, LIME, bold = true).withMargin(top = 8, bottom = 8))
                for (i in 0 until followed.length()) {
                    val item = followed.optJSONObject(i) ?: continue
                    val card = cardColumn()
                    val feedMatch = findCurrentMatch(item.optString("match_id"))
                    if (feedMatch != null) {
                        val logos = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
                        logos.addView(logoView(feedLogoUrl(feedMatch, "O1IMG", "O1I", "logo_teams"), item.optString("home"), 32), LinearLayout.LayoutParams(dp(32), dp(32)))
                        logos.addView(logoView(feedLogoUrl(feedMatch, "O2IMG", "O2I", "logo_teams"), item.optString("away"), 32), LinearLayout.LayoutParams(dp(32), dp(32)).apply { leftMargin = dp(6) })
                        card.addView(logos)
                    }
                    card.addView(label("${item.optString("home")} vs ${item.optString("away")}", 15f, WHITE, bold = true))
                    card.addView(label("${item.optString("league")} · ${followStatusLabel(item.optString("status"))} · ${formatScore(item)}", 12f, MUTED).withMargin(top = 6))
                    val timeline = item.optJSONArray("timeline") ?: JSONArray()
                    if (timeline.length() > 0) {
                        card.addView(label("Chronologie · ${timeline.length()} relevé(s)", 11f, MUTED, bold = true).withMargin(top = 5))
                        for (j in 0 until minOf(timeline.length(), 5)) {
                            val event = timeline.optJSONObject(j) ?: continue
                            card.addView(label("${isoUtcDate(event.optString("observed_at"))} · ${event.optString("state")} · ${jsonText(event, "home_score")} : ${jsonText(event, "away_score")} · ${event.optString("source")}", 10f, MUTED).withMargin(top = 3))
                        }
                    }
                    val id = item.optString("match_id")
                    card.addView(actionButton("Ne plus suivre") { unfollowMatch(id, status, league) }, fullWidth().also { it.topMargin = dp(7) })
                    content.addView(card, fullWidth().also { it.bottomMargin = dp(8) })
                }
            }
            val rows = json.optJSONArray("rows") ?: JSONArray()
            content.addView(label("JOURNAL DES SÉLECTIONS", 12f, LIME, bold = true).withMargin(top = 8, bottom = 8))
            if (rows.length() == 0) content.addView(messageCard("Aucune sélection pour ces filtres."))
            for (i in 0 until rows.length()) {
                val row = rows.optJSONObject(i) ?: continue
                val card = cardColumn()
                val feedMatch = findCurrentMatch(row.optString("match_id"))
                if (feedMatch != null) {
                    val logos = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
                    logos.addView(logoView(feedLogoUrl(feedMatch, "O1IMG", "O1I", "logo_teams"), row.optString("home"), 30), LinearLayout.LayoutParams(dp(30), dp(30)))
                    logos.addView(logoView(feedLogoUrl(feedMatch, "O2IMG", "O2I", "logo_teams"), row.optString("away"), 30), LinearLayout.LayoutParams(dp(30), dp(30)).apply { leftMargin = dp(6) })
                    card.addView(logos)
                }
                card.addView(label("${row.optString("home")} vs ${row.optString("away")}", 15f, WHITE, bold = true))
                if (row.optBoolean("locked")) {
                    card.addView(label("${row.optString("league")} · Prédiction réservée", 12f, MUTED).withMargin(top = 6))
                    card.addView(label("🔒 Choix masqué · ${trackingStatusLabel(row.optString("status"))}", 12f, LIME).withMargin(top = 6))
                    card.addView(actionButton("Débloquer la prédiction") {
                        unlockTrackedPrediction(row.optString("match_id"))
                    }, fullWidth().also { it.topMargin = dp(8) })
                } else {
                    card.addView(label("${row.optString("league")} · ${row.optString("market")} — ${row.optString("selection")}", 12f, MUTED).withMargin(top = 6))
                    card.addView(label("${row.optDouble("probability", 0.0).times(100).toInt()}% · cote ${jsonText(row, "book_odds", jsonText(row, "fair_odds"))} · ${trackingStatusLabel(row.optString("status"))}", 12f, LIME).withMargin(top = 6))
                    card.addView(label("Moteur ${row.optString("engine", "—")} · source ${row.optString("source", "—")} · coupon ${jsonText(row, "coupon_code")}", 10f, MUTED).withMargin(top = 4))
                }
                if (row.optBoolean("live")) card.addView(label("En direct · ${row.opt("live_home")} : ${row.opt("live_away")}", 12f, WHITE).withMargin(top = 5))
                content.addView(card, fullWidth().also { it.bottomMargin = dp(8) })
            }
        }
    }

    private fun unlockTrackedPrediction(matchId: String) {
        val match = findCurrentMatch(matchId)
        if (match == null) {
            Toast.makeText(this, "Ce match n’est plus disponible à l’analyse.", Toast.LENGTH_LONG).show()
            return
        }
        requestMatchAnalysis(match)
    }

    private fun followStatusLabel(status: String): String = when (status) {
        "finished" -> "Terminé"
        "live" -> "En direct"
        "upcoming" -> "À venir"
        "unknown" -> "État inconnu"
        else -> status.ifBlank { "—" }
    }

    private fun trackingStatusLabel(status: String): String = when (status) {
        "pending" -> "En attente"
        "won" -> "Gagnée"
        "lost" -> "Perdue"
        "void" -> "Annulée"
        "half_won" -> "Demi-gagnée"
        "half_lost" -> "Demi-perdue"
        "unknown" -> "À vérifier"
        "unverifiable" -> "Non vérifiable"
        "review_required" -> "En revue"
        else -> status.ifBlank { "—" }
    }

    private fun formatScore(row: JSONObject): String = if (row.isNull("home_score") || row.isNull("away_score")) "Score en attente" else "Score ${row.opt("home_score")} : ${row.opt("away_score")}"

    private fun jsonText(row: JSONObject?, key: String, fallback: String = "—"): String {
        if (row == null || row.isNull(key)) return fallback
        val value = row.optString(key, "").trim()
        return if (value.isEmpty() || value == "null") fallback else value
    }

    private fun isoUtcDate(value: String?): String {
        val raw = value?.trim().orEmpty()
        if (raw.isEmpty() || raw == "null") return "—"
        return runCatching {
            val parser = java.text.SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss", java.util.Locale.US).apply {
                timeZone = java.util.TimeZone.getTimeZone("UTC")
                isLenient = false
            }
            val output = java.text.SimpleDateFormat("dd/MM · HH:mm", java.util.Locale.getDefault()).apply {
                timeZone = java.util.TimeZone.getTimeZone("UTC")
            }
            output.format(parser.parse(raw)!!) + " UTC"
        }.getOrDefault(raw)
    }

    private fun unfollowMatch(matchId: String, status: String, league: String) {
        request("Retrait du match…", { api.delete("/api/matches/$matchId/follow") }) { result ->
            if (result.ok) {
                NotificationStore(this).removeFollow(matchId)
                NotificationScheduler.cancelKickoff(this, matchId)
            } else {
                Toast.makeText(this, result.errorMessage("Impossible de retirer ce match du suivi."), Toast.LENGTH_LONG).show()
            }
            showTracking(status, league)
        }
    }

    private fun loadTrackingCsv(status: String, league: String) {
        request("Préparation du CSV…", { api.get("/api/tracking/data?status=$status&league=${java.net.URLEncoder.encode(league, "UTF-8")}&limit=1000") }) { result ->
            val rows = result.jsonOrNull()?.optJSONArray("rows")
            if (!result.ok || rows == null) { Toast.makeText(this, result.errorMessage("Export impossible."), Toast.LENGTH_LONG).show(); return@request }
            val columns = listOf("home", "away", "league", "kickoff", "market", "selection", "probability", "fair_odds", "book_odds", "status", "home_score", "away_score", "coupon_code")
            fun csv(value: String) = "\"${value.replace("\"", "\"\"")}\""
            val lines = ArrayList<String>()
            lines.add(columns.joinToString(";"))
            for (i in 0 until rows.length()) {
                val row = rows.optJSONObject(i) ?: continue
                lines.add(columns.joinToString(";") { csv(row.opt(it)?.toString()?.takeIf { value -> value != "null" } ?: "") })
            }
            createExport("suivi-oracxpred.csv", "text/csv", "\uFEFF" + lines.joinToString("\r\n"))
        }
    }

    private fun showMore() {
        updateNavActive("profile")
        noteScreen("profile") { showMore() }
        clearContent()
        val loggedIn = hasSession()
        val hero = profileHeroCard()
        content.addView(hero.view, fullWidth().also { it.bottomMargin = dp(18) })
        val statValues = LinkedHashMap<String, TextView>()
        if (loggedIn) {
            content.addView(label("Mes statistiques", 20f, WHITE, bold = true).withMargin(top = 2, bottom = 10))
            val remaining = statTile(R.drawable.ic_layers, "Prédictions restantes")
            val used = statTile(R.drawable.ic_trend, "Prédictions utilisées")
            val consultations = statTile(R.drawable.ic_eye, "Consultations aujourd’hui")
            val accountType = statTile(R.drawable.ic_crown, "Type de compte")
            statValues["remaining"] = remaining.second
            statValues["used"] = used.second
            statValues["consultations"] = consultations.second
            statValues["type"] = accountType.second
            content.addView(statRow(remaining.first, used.first), fullWidth().also { it.bottomMargin = dp(11) })
            content.addView(statRow(consultations.first, accountType.first), fullWidth().also { it.bottomMargin = dp(12) })
            val trialNote = label("", 12f, LIME, bold = true)
            trialNote.visibility = View.GONE
            content.addView(trialNote, fullWidth().also { it.bottomMargin = dp(12) })
            content.addView(profileCta("Obtenir des prédictions", "Choisir une offre et contacter l’administrateur") { showOffers(origin = "profile") }, fullWidth().also { it.bottomMargin = dp(20) })
            val generation = contentGeneration
            executor.execute {
                val summary = accountSummary()
                val profileResult = profileSnapshot()
                val portalResult = runCatching { api.get("/profile") }.getOrNull()
                val summaryJson = summary?.takeIf { it.ok }?.jsonOrNull()
                val profile = profileResult?.takeIf { it.ok }?.jsonOrNull()?.optJSONObject("profile")
                val usedFromPortal = portalResult?.takeIf { it.ok }?.let { response ->
                    runCatching {
                        val doc = org.jsoup.Jsoup.parse(response.body)
                        doc.select("div.stat").firstOrNull { stat ->
                            stat.selectFirst("span")?.text()?.contains("utilisées", true) == true
                        }?.selectFirst("strong")?.text()?.trim()
                    }.getOrNull()
                }
                mainHandler.post {
                    if (generation != contentGeneration) return@post
                    if (summary?.status == 401 || profileResult?.status == 401) {
                        expireSession()
                        showMore()
                        return@post
                    }
                    if (profile != null) {
                        profileAvatarUrl = profile.optString("avatar_url").takeIf { it.isNotBlank() && it != "null" }
                        profileDisplayName = profile.optString("username").ifBlank { profileDisplayName }
                        hero.name.text = profileDisplayName.ifBlank { "Mon compte" }
                        hero.avatarHost.removeAllViews()
                        hero.avatarHost.addView(avatarView(profileAvatarUrl, profileDisplayName, 64), FrameLayout.LayoutParams(-1, -1))
                    }
                    val account = summaryJson?.optJSONObject("account")
                    val credits = summaryJson?.optJSONObject("credits")
                    credits?.let {
                        statValues["remaining"]?.text = formatCount(it.optInt("available", 0))
                        statValues["consultations"]?.text = formatCount(it.optInt("consulted_today", 0))
                        if (!isAdminAccount && it.optBoolean("trial_available")) {
                            trialNote.text = TRIAL_PROFILE_NOTE
                            trialNote.visibility = View.VISIBLE
                        }
                    }
                    val usedValue = usedFromPortal?.takeIf(String::isNotBlank)
                        ?: credits?.optString("predictions_used")?.takeIf { it.isNotBlank() && it != "null" }
                    statValues["used"]?.text = usedValue ?: "—"
                    val admin = account?.optBoolean("is_admin") == true || profile?.optBoolean("is_admin") == true
                    statValues["type"]?.text = if (admin) "Admin" else "Membre"
                    hero.badge.text = if (admin) "♛  Administrateur ORACXPRED" else "✓  Membre ORACXPRED"
                }
            }
        } else {
            content.addView(actionButton("Se connecter pour voir mes statistiques") { showLogin("Connectez-vous pour accéder à votre espace personnel.") }, fullWidth().also { it.bottomMargin = dp(9) })
            content.addView(secondaryButton("Créer un compte") { showRegister() }, fullWidth().also { it.bottomMargin = dp(18) })
        }

        if (loggedIn) {
            content.addView(label("Mon compte", 15f, WHITE, bold = true).withMargin(top = 2, bottom = 8))
            val accountRows = mutableListOf<View>()
            accountRows.add(menuRow(R.drawable.ic_person, "Modifier mon profil", "Nom, e-mail et photo") { openPortal("/profile") })
            accountRows.add(menuRow(R.drawable.ic_image, "Photo de profil", "Changer l’image de votre compte depuis le téléphone") { pickProfilePhoto() })
            val creditsRow = menuRow(R.drawable.ic_card, "Crédits et forfaits", "Choisir une offre et contacter l’administrateur") { showOffers(origin = "profile") }
            accountRows.add(creditsRow)
            tutorialAnchors["profile.credits"] = creditsRow
            accountRows.add(menuRow(R.drawable.ic_layers, "Mon solde et historique", "Solde, alertes et détail des débits") { showCredits() })
            accountRows.add(menuRow(R.drawable.ic_bell, "Messages", "Résultats, coupons, compte et annonces") { showNotifications() })
            accountRows.add(menuRow(R.drawable.ic_history, "Historique des prédictions", "Vos coupons et leurs résultats") { showHistory() })
            accountRows.add(menuRow(R.drawable.ic_settings, "Paramètres et sécurité", "Alertes, mot de passe et session") { showSettings() })
            if (isAdminAccount) accountRows.add(menuRow(R.drawable.ic_shield, "Espace administrateur", "Gestion complète de la plateforme") { showAdminMenu() })
            val accountGroup = actionGroup(accountRows)
            tutorialAnchors["profile.account"] = accountGroup
            content.addView(accountGroup, fullWidth().also { it.bottomMargin = dp(18) })
        }

        content.addView(label("Explorer ORACXPRED", 15f, WHITE, bold = true).withMargin(top = 2, bottom = 8))
        val explorerRows = mutableListOf<View>()
        if (loggedIn) explorerRows.add(menuRow(R.drawable.ic_spark, "Assistant IA", "Posez vos questions sur les matchs") { showAssistant() })
        explorerRows.add(menuRow(R.drawable.ic_trophy, "Concours des moteurs", "Classement et duels") { showContest() })
        explorerRows.add(menuRow(R.drawable.ic_calendar, "Matchs collectés", "Base de données des rencontres") { showCollectedMatches() })
        explorerRows.add(menuRow(R.drawable.ic_image, "Ma galerie d’images", "Coupons et prédictions exportés") { showGallery() })
        content.addView(actionGroup(explorerRows), fullWidth().also { it.bottomMargin = dp(18) })

        content.addView(label("Services", 15f, WHITE, bold = true).withMargin(top = 2, bottom = 8))
        val serviceRows = mutableListOf<View>()
        serviceRows.add(menuRow(R.drawable.ic_help, "Tutoriel de prise en main", "Revoir la visite guidée de l’application") { launchTutorial() })
        serviceRows.add(menuRow(R.drawable.ic_theme, "Apparence", "Thème · ${themeModeLabel()}") { showThemeDialog("profile") })
        serviceRows.add(menuRow(R.drawable.ic_trend, "Statistiques du collecteur", "Indicateurs du service") { showCollectorStats() })
        serviceRows.add(menuRow(R.drawable.ic_code, "Page développeur", "À propos de SOLITAIRE HACK") { showDeveloperPage() })
        if (loggedIn) serviceRows.add(menuRow(R.drawable.ic_logout, "Déconnexion", null) { logout() })
        val serviceGroup = actionGroup(serviceRows)
        tutorialAnchors["profile.services"] = serviceGroup
        content.addView(serviceGroup, fullWidth())
    }

    private fun profileHeroCard(): ProfileHeroRefs {
        val card = cardColumn()
        card.setPadding(dp(16), dp(16), dp(14), dp(16))
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        val avatarHost = FrameLayout(this)
        avatarHost.addView(avatarView(profileAvatarUrl, profileDisplayName, 64), FrameLayout.LayoutParams(-1, -1))
        // Toucher l’avatar ouvre directement la galerie : c’est le geste attendu
        // pour changer une photo de profil, sans passer par le portail web.
        avatarHost.isClickable = true
        avatarHost.setOnClickListener {
            if (hasSession()) pickProfilePhoto()
            else showLogin("Connectez-vous pour changer votre photo de profil.")
        }
        row.addView(avatarHost, LinearLayout.LayoutParams(dp(64), dp(64)))
        val details = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(14), 0, dp(8), 0)
        }
        val name = label(
            if (hasSession()) profileDisplayName.ifBlank { "Mon compte" } else "Connexion requise",
            19f,
            WHITE,
            bold = true
        )
        details.addView(name)
        details.addView(label("Espace personnel", 12f, MUTED).withMargin(top = 3))
        val badge = label(
            if (hasSession()) "✓  Membre ORACXPRED" else "Se connecter pour continuer",
            10f,
            ACCENT_DARK,
            bold = true
        ).apply {
            setPadding(dp(9), dp(5), dp(9), dp(5))
            background = pillBackground(SOFT_PURPLE)
        }
        details.addView(badge, LinearLayout.LayoutParams(-2, -2).apply { topMargin = dp(8) })
        row.addView(details, LinearLayout.LayoutParams(0, -2, 1f))
        row.addView(iconView(R.drawable.ic_chevron, 20, MUTED), LinearLayout.LayoutParams(dp(20), dp(20)))
        card.addView(row)
        card.isClickable = true
        card.setOnClickListener {
            if (hasSession()) openPortal("/profile")
            else showLogin("Connectez-vous pour accéder à votre espace personnel.")
        }
        return ProfileHeroRefs(card, name, badge, avatarHost)
    }

    private fun statTile(iconRes: Int, caption: String): Pair<View, TextView> {
        val tile = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(14), dp(14), dp(14), dp(15))
            background = GradientDrawable().apply {
                setColor(PANEL)
                cornerRadius = dp(16).toFloat()
                setStroke(dp(1), LINE)
            }
            elevation = dp(1).toFloat()
            minimumHeight = dp(126)
        }
        tile.addView(iconView(iconRes, 21, LIME), LinearLayout.LayoutParams(dp(21), dp(21)))
        val value = label("—", 24f, WHITE, bold = true).apply { setPadding(0, dp(10), 0, 0) }
        tile.addView(value)
        tile.addView(label(caption, 11f, MUTED).withMargin(top = 4))
        return tile to value
    }

    private fun statRow(first: View, second: View): View = LinearLayout(this).apply {
        orientation = LinearLayout.HORIZONTAL
        addView(first, LinearLayout.LayoutParams(0, -2, 1f).apply { rightMargin = dp(6) })
        addView(second, LinearLayout.LayoutParams(0, -2, 1f).apply { leftMargin = dp(6) })
    }

    private fun readingTile(value: String, caption: String): View = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        setPadding(dp(12), dp(10), dp(12), dp(11))
        background = softBox(12)
        addView(label(value, 20f, LIME, bold = true))
        addView(label(caption, 10f, MUTED).withMargin(top = 2))
    }

    private fun confidenceWords(percent: Double): String = when {
        percent >= 70 -> "très probable"
        percent >= 55 -> "probable"
        percent >= 45 -> "match serré, issue incertaine"
        else -> "peu probable"
    }

    /**
     * Enrobe la prédiction retenue d'un dégradé qui clignote : le fond oscille
     * entre l'indigo/violet (couleurs de l'application) et le corail/ambre,
     * pendant que le texte pulse doucement. Cycle complet de 1,6 s, donc sous
     * le seuil de 3 clignotements par seconde. Si les animations système sont
     * coupées, la prédiction garde le dégradé fixe.
     */
    private fun pulseSelection(view: TextView) {
        val coldStart = blendColor(PANEL, GRADIENT_START, 0.34f)
        val coldEnd = blendColor(PANEL, GRADIENT_END, 0.30f)
        val warmStart = blendColor(PANEL, DANGER, 0.30f)
        val warmEnd = blendColor(PANEL, WARN, 0.26f)
        val coldStroke = blendColor(LINE, LIME, 0.60f)
        val warmStroke = blendColor(LINE, DANGER, 0.60f)
        val envelope = GradientDrawable(
            GradientDrawable.Orientation.TL_BR,
            intArrayOf(coldStart, coldEnd)
        ).apply {
            cornerRadius = dp(16).toFloat()
            setStroke(dp(1), coldStroke)
        }
        view.setPadding(dp(12), dp(7), dp(12), dp(7))
        view.background = envelope

        val scale = Settings.Global.getFloat(
            contentResolver, Settings.Global.ANIMATOR_DURATION_SCALE, 1f
        )
        if (scale == 0f) return
        val animator = ValueAnimator.ofFloat(0f, 1f).apply {
            duration = 800L
            repeatMode = ValueAnimator.REVERSE
            repeatCount = ValueAnimator.INFINITE
            interpolator = AccelerateDecelerateInterpolator()
            addUpdateListener {
                val t = it.animatedValue as Float
                envelope.colors = intArrayOf(
                    blendColor(coldStart, warmStart, t),
                    blendColor(coldEnd, warmEnd, t)
                )
                envelope.setStroke(dp(1), blendColor(coldStroke, warmStroke, t))
                view.alpha = 1f - 0.28f * t
            }
        }
        view.addOnAttachStateChangeListener(object : View.OnAttachStateChangeListener {
            override fun onViewAttachedToWindow(v: View) {
                if (!animator.isRunning) animator.start()
            }

            override fun onViewDetachedFromWindow(v: View) {
                animator.cancel()
                v.alpha = 1f
            }
        })
    }

    /** Traduit un choix technique (« Moins · 2,5 ») en phrase du quotidien. */
    private fun plainBetPhrase(market: String, selection: String, line: Double?, home: String, away: String): String {        val family = market.substringBefore(" · ").trim()
        val raw = selection.trim().lowercase(java.util.Locale.FRENCH).replace(" ", "")
        val homeName = home.ifBlank { "l’équipe domicile" }
        val awayName = away.ifBlank { "l’équipe extérieur" }
        val isOver = raw.startsWith("plus") || raw.startsWith("over")
        val isUnder = raw.startsWith("moins") || raw.startsWith("under")
        val goals = line?.let { if (isOver) kotlin.math.ceil(it).toInt() else kotlin.math.floor(it).toInt() }
        val team = when {
            selection.equals(home, ignoreCase = true) -> homeName
            selection.equals(away, ignoreCase = true) -> awayName
            else -> selection.trim()
        }
        return when {
            family.startsWith("1X2") -> when {
                selection.equals(home, ignoreCase = true) -> "victoire de $homeName"
                selection.equals(away, ignoreCase = true) -> "victoire de $awayName"
                raw.contains("nul") || raw == "x" || raw == "draw" -> "match nul"
                else -> selection.ifBlank { "le choix des moteurs" }
            }
            family.startsWith("Double chance") -> when {
                raw == "1x" || selection.equals(home, ignoreCase = true) -> "$homeName ne perd pas (victoire ou nul)"
                raw == "x2" || selection.equals(away, ignoreCase = true) -> "$awayName ne perd pas (victoire ou nul)"
                raw == "12" -> "aucun match nul"
                else -> selection.ifBlank { "double chance" }
            }
            family.startsWith("Total de buts") && goals != null ->
                if (isOver) "au moins $goals buts dans le match" else "au plus $goals buts dans le match"
            family.startsWith("Les deux équipes marquent") ->
                if (raw.startsWith("oui") || raw.startsWith("yes")) "les deux équipes marquent"
                else "au moins une équipe ne marque pas"
            family.startsWith("Total équipe") && goals != null && isOver ->
                "${if (family.contains("extérieur")) awayName else homeName} marque au moins $goals but${if (goals > 1) "s" else ""}"
            family.startsWith("Pair / impair") ->
                if (raw.startsWith("pair") || raw.startsWith("even")) "un nombre total de buts pair"
                else "un nombre total de buts impair"
            family.startsWith("Score exact") -> "un score exact de ${selection.ifBlank { "—" }}"
            family.startsWith("Handicap") && line != null ->
                "$team avec un handicap de ${line.toString().removeSuffix(".0")}"
            else -> if (selection.isBlank()) family else "$selection ($family)"
        }
    }

    private fun profileCta(title: String, subtitle: String, action: () -> Unit): View {
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(18), dp(16), dp(16), dp(16))
            background = GradientDrawable(GradientDrawable.Orientation.TL_BR, intArrayOf(GRADIENT_START, GRADIENT_END)).apply {
                cornerRadius = dp(16).toFloat()
            }
            elevation = dp(2).toFloat()
            isClickable = true
            setOnClickListener { action() }
        }
        box.addView(iconView(R.drawable.ic_bolt, 26, palette.onGradient), LinearLayout.LayoutParams(dp(26), dp(26)))
        val texts = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(13), 0, dp(8), 0)
        }
        texts.addView(label(title, 17f, palette.onGradient, bold = true))
        texts.addView(label(subtitle, 11f, withAlpha(palette.onGradient, 220)).withMargin(top = 3))
        box.addView(texts, LinearLayout.LayoutParams(0, -2, 1f))
        box.addView(iconView(R.drawable.ic_chevron, 20, withAlpha(palette.onGradient, 220)), LinearLayout.LayoutParams(dp(20), dp(20)))
        return box
    }

    private fun actionGroup(rows: List<View>): View {
        val group = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = GradientDrawable().apply {
                setColor(PANEL)
                cornerRadius = dp(18).toFloat()
                setStroke(dp(1), LINE)
            }
            elevation = dp(2).toFloat()
        }
        rows.forEachIndexed { index, row ->
            if (index > 0) group.addView(View(this).apply { setBackgroundColor(LINE) }, LinearLayout.LayoutParams(-1, dp(1)))
            group.addView(row)
        }
        return group
    }

    private fun menuRow(iconRes: Int, title: String, subtitle: String?, action: () -> Unit): View {
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(14), dp(12), dp(14), dp(12))
            minimumHeight = dp(56)
            isClickable = true
            setOnClickListener { action() }
        }
        val badge = FrameLayout(this).apply {
            background = GradientDrawable().apply {
                setColor(SOFT_PURPLE)
                cornerRadius = dp(11).toFloat()
            }
        }
        badge.addView(ImageView(this).apply {
            setImageResource(iconRes)
            setColorFilter(ACCENT_DARK)
            contentDescription = null
        }, FrameLayout.LayoutParams(dp(19), dp(19), Gravity.CENTER))
        row.addView(badge, LinearLayout.LayoutParams(dp(38), dp(38)))
        val texts = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(12), 0, dp(8), 0)
        }
        texts.addView(label(title, 14f, WHITE, bold = true))
        if (!subtitle.isNullOrBlank()) texts.addView(label(subtitle, 11f, MUTED).withMargin(top = 2))
        row.addView(texts, LinearLayout.LayoutParams(0, -2, 1f))
        row.addView(iconView(R.drawable.ic_chevron, 18, MUTED), LinearLayout.LayoutParams(dp(18), dp(18)))
        return row
    }

    private fun iconView(iconRes: Int, sizeDp: Int, tint: Int): ImageView = ImageView(this).apply {
        setImageResource(iconRes)
        setColorFilter(tint)
        scaleType = ImageView.ScaleType.FIT_CENTER
        contentDescription = null
        layoutParams = LinearLayout.LayoutParams(dp(sizeDp), dp(sizeDp))
    }

    private fun formatCount(value: Int): String = String.format(java.util.Locale.FRANCE, "%,d", value)
        .replace('\u202F', ' ')
        .replace('\u00A0', ' ')

    private fun installedVersionCode(): Long = runCatching {
        val info = packageManager.getPackageInfo(packageName, 0)
        if (Build.VERSION.SDK_INT >= 28) info.longVersionCode else @Suppress("DEPRECATION") info.versionCode.toLong()
    }.getOrDefault(0L)

    private fun installedVersionName(): String =
        runCatching { packageManager.getPackageInfo(packageName, 0).versionName }
            .getOrNull().orEmpty().ifBlank { "inconnue" }

    private fun updatePrefs() = getSharedPreferences(UPDATE_PREFS, MODE_PRIVATE)

    /** Lit le bloc latest_android de /api/app/config, en tolérant les anciens serveurs. */
    private fun latestUpdate(result: ApiResult): UpdateInfo? {
        if (!result.ok) return null
        val latest = result.jsonOrNull()
            ?.optJSONObject("config")
            ?.optJSONObject("latest_android")
            ?: return null
        if (!latest.optBoolean("available", true)) return null
        val version = latest.optString("version").trim().takeIf { it.isNotEmpty() } ?: return null
        val versionCode = latest.optLong("version_code", 0L)
        if (versionCode <= 0L) return null
        val sha256 = (latest.opt("sha256") as? String)
            ?.trim()
            ?.lowercase()
            ?.takeIf { it.matches(Regex("^[0-9a-f]{64}$")) }
        val notes = latest.optJSONArray("notes")?.let { array ->
            (0 until array.length()).mapNotNull { index ->
                array.optString(index).trim().takeIf(String::isNotEmpty)
            }
        } ?: emptyList()
        return UpdateInfo(
            version = version,
            versionCode = versionCode,
            downloadUrl = resolveUpdateUrl(latest.optString("download_url").trim()),
            sha256 = sha256,
            sizeBytes = latest.optLong("size_bytes", 0L).coerceAtLeast(0L),
            notes = notes,
        )
    }

    /** Le serveur 1.5.6 renvoyait /telecharger (HTML) au lieu du binaire APK. */
    private fun resolveUpdateUrl(raw: String): String {
        val base = SERVER_ORIGIN.trimEnd('/')
        if (raw.isBlank()) return base + APK_DOWNLOAD_PATH
        val absolute = when {
            raw.startsWith("http://", ignoreCase = true) || raw.startsWith("https://", ignoreCase = true) -> raw
            raw.startsWith("/") -> base + raw
            else -> "$base/${raw.trimStart('/')}"
        }
        val withoutQuery = absolute.substringBefore('?').trimEnd('/')
        return if (withoutQuery.endsWith("/telecharger")) base + APK_DOWNLOAD_PATH else absolute
    }

    /** Compare la version installée à celle publiée et propose la mise à jour.
     *
     *  Tourne toujours sur `updateExecutor` : le démarrage et les gestes ne
     *  bloquent jamais l'interface. `force` ignore les intervalles (geste de
     *  tirage ou notification touchée), pas le contrôle déjà en cours.
     */
    private fun checkForAppUpdate(force: Boolean = false) {
        if (updateCheckInFlight || updateExecutor.isShutdown) return
        val prefs = updatePrefs()
        val now = System.currentTimeMillis()
        val firstOfSession = !updateCheckedSinceLaunch
        updateCheckedSinceLaunch = true
        if (!force && !firstOfSession && now - prefs.getLong("last_check_at", 0L) < UPDATE_CHECK_INTERVAL_MS) return
        if (!force && !firstOfSession && now - prefs.getLong("last_attempt_at", 0L) < UPDATE_RETRY_INTERVAL_MS) return
        updateCheckInFlight = true
        // Toucher la notification de mise à jour est une demande explicite :
        // elle passe outre le report de 3 jours choisi avec « Plus tard ».
        val promptEvenIfSnoozed = forceUpdatePrompt
        forceUpdatePrompt = false
        prefs.edit().putLong("last_attempt_at", now).apply()
        runCatching {
            updateExecutor.execute {
                try {
                    val result = runCatching { api.get("/api/app/config") }.getOrNull()
                    val info = result?.let { latestUpdate(it) }
                    if (info == null) {
                        // Réseau pas encore prêt au démarrage à froid : on retente
                        // pendant que l'écran est visible au lieu d'attendre un retour.
                        scheduleUpdateRetry()
                        return@execute
                    }
                    prefs.edit().putLong("last_check_at", System.currentTimeMillis()).apply()
                    if (info.versionCode <= installedVersionCode()) {
                        // Version installée : la pastille de rappel n'a plus lieu d'être.
                        prefs.edit().remove("notified_code").apply()
                        NotificationHelper.cancelUpdate(this)
                        return@execute
                    }
                    val snoozed = !promptEvenIfSnoozed &&
                        prefs.getLong("dismissed_code", 0L) >= info.versionCode &&
                        System.currentTimeMillis() - prefs.getLong("dismissed_at", 0L) < UPDATE_SNOOZE_MS
                    if (snoozed) return@execute
                    // Une seule pastille par version : les contrôles suivants ne
                    // la recréent pas, mais le dialogue reste proposé.
                    if (prefs.getLong("notified_code", 0L) < info.versionCode) {
                        NotificationHelper.showUpdateAvailable(this, info.version)
                        prefs.edit().putLong("notified_code", info.versionCode).apply()
                    }
                    mainHandler.post {
                        if (!isFinishing && !isDestroyed && updateDialog?.isShowing != true) {
                            showUpdateDialog(info)
                        }
                    }
                } finally {
                    updateCheckInFlight = false
                }
            }
        }.onFailure { updateCheckInFlight = false }
    }

    private fun scheduleUpdateRetry() {
        mainHandler.postDelayed({
            if (!isFinishing && !isDestroyed) checkForAppUpdate()
        }, UPDATE_RETRY_INTERVAL_MS + 5_000L)
    }

    private fun showUpdateDialog(info: UpdateInfo) {
        if (isFinishing || isDestroyed || updateProgress?.isShowing == true) return
        runCatching { updateDialog?.dismiss() }
        var dialog: Dialog? = null
        dialog = updateCardDialog("ORACXPRED ${info.version}") { body ->
            body.addView(label("Version installée · ${installedVersionName()}", 12f, palette.muted))
            body.addView(View(this).apply { setBackgroundColor(palette.border) },
                LinearLayout.LayoutParams(-1, dp(1)).apply { topMargin = dp(14) })
            if (info.notes.isNotEmpty()) {
                body.addView(updateSectionLabel("Nouveautés de la ${info.version}"))
                info.notes.forEach { note ->
                    body.addView(updateFactRow(note), fullWidth().also { it.topMargin = dp(6) })
                }
            }
            body.addView(updateSectionLabel("À savoir"))
            updateFacts(info).forEach { fact ->
                body.addView(updateFactRow(fact), fullWidth().also { it.topMargin = dp(6) })
            }
            body.addView(actionButton("Mettre à jour") {
                dialog?.dismiss()
                installUpdate(info)
            }, LinearLayout.LayoutParams(-1, dp(50)).apply { topMargin = dp(18) })
            val footer = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER
            }
            footer.addView(textButton("Plus tard", palette.muted) {
                dialog?.dismiss()
                snoozeUpdate(info)
            }, LinearLayout.LayoutParams(0, -2, 1f))
            footer.addView(textButton("Ouvrir le site", palette.accentDark) {
                dialog?.dismiss()
                openDownloadPage()
            }, LinearLayout.LayoutParams(0, -2, 1f))
            body.addView(footer, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(2) })
        }
        // Fermer la carte (retour, appui à côté) vaut « Plus tard ».
        dialog?.setOnCancelListener { snoozeUpdate(info) }
        dialog?.show()
        updateDialog = dialog
    }

    /**
     * Carte commune aux fenêtres de mise à jour : en-tête teinté avec l'icône
     * et le numéro de version, puis un corps libre. Les couleurs suivent la
     * palette active, donc la carte reste lisible en thème clair comme sombre.
     */
    private fun updateCardDialog(title: String, build: (LinearLayout) -> Unit): Dialog {
        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = GradientDrawable().apply {
                setColor(palette.panel)
                cornerRadius = dp(24).toFloat()
                setStroke(dp(1), palette.border)
            }
        }
        val header = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(18), dp(18), dp(18), dp(16))
            // Dégradé très léger : le haut de la carte prend la teinte de la marque.
            background = GradientDrawable(
                GradientDrawable.Orientation.TL_BR,
                intArrayOf(withAlpha(palette.accent, 0x2E), withAlpha(palette.gradientEnd, 0x12)),
            ).apply {
                cornerRadii = floatArrayOf(
                    dp(23).toFloat(), dp(23).toFloat(), dp(23).toFloat(), dp(23).toFloat(),
                    0f, 0f, 0f, 0f
                )
            }
        }
        val badge = LinearLayout(this).apply {
            gravity = Gravity.CENTER
            background = GradientDrawable(
                GradientDrawable.Orientation.TL_BR,
                intArrayOf(palette.gradientStart, palette.gradientEnd),
            ).apply {
                cornerRadius = dp(15).toFloat()
            }
        }
        badge.addView(iconView(R.drawable.ic_update, 22, palette.onGradient), LinearLayout.LayoutParams(dp(22), dp(22)))
        header.addView(badge, LinearLayout.LayoutParams(dp(46), dp(46)))
        val texts = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(13), 0, 0, 0)
        }
        texts.addView(label("Mise à jour", 9.5f, palette.accentPillText, bold = true).apply { letterSpacing = 0.14f })
        texts.addView(label(title, 20f, palette.text, bold = true).withMargin(top = 3))
        header.addView(texts, LinearLayout.LayoutParams(0, -2, 1f))
        card.addView(header)

        val body = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(18), dp(16), dp(18), dp(10))
        }
        build(body)
        card.addView(body)

        return Dialog(this, R.style.Theme_ORACXPRED_Card).apply {
            setContentView(card)
            setCancelable(true)
            setCanceledOnTouchOutside(true)
            window?.apply {
                setBackgroundDrawable(ColorDrawable(Color.TRANSPARENT))
                setLayout(cardWidth(), ViewGroup.LayoutParams.WRAP_CONTENT)
                setGravity(Gravity.CENTER)
                addFlags(WindowManager.LayoutParams.FLAG_DIM_BEHIND)
                setDimAmount(0.55f)
            }
        }
    }

    private fun cardWidth(): Int = minOf(resources.displayMetrics.widthPixels - dp(44), dp(400))

    private fun updateSectionLabel(text: String): TextView =
        label(text.uppercase(java.util.Locale.FRENCH), 9.5f, palette.muted, bold = true).apply {
            letterSpacing = 0.14f
            layoutParams = LinearLayout.LayoutParams(-1, -2).apply {
                topMargin = dp(16)
                bottomMargin = dp(2)
            }
        }

    /** Faits vérifiables de l'opération : rien qui dépende d'une note serveur. */
    private fun updateFacts(info: UpdateInfo): List<String> {
        val size = formatUpdateSize(info.sizeBytes)
        return listOf(
            if (size.isBlank()) "Installateur officiel ORACXPRED" else "Installateur officiel · $size",
            "Fichier vérifié avant l’installation",
            "Android demande une dernière confirmation",
        )
    }

    private fun updateFactRow(text: String): LinearLayout {
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        row.addView(View(this).apply { background = roundedFill(withAlpha(palette.accent, 0x80), 3) },
            LinearLayout.LayoutParams(dp(6), dp(6)).apply { rightMargin = dp(10) })
        row.addView(label(text, 12.5f, palette.muted), LinearLayout.LayoutParams(0, -2, 1f))
        return row
    }

    private fun textButton(text: String, color: Int, action: () -> Unit): TextView =
        label(text, 13f, color, bold = true).apply {
            gravity = Gravity.CENTER
            isClickable = true
            isFocusable = true
            setPadding(dp(8), dp(13), dp(8), dp(13))
            background = tapRipple()
            setOnClickListener { action() }
        }

    private fun tapRipple(): android.graphics.drawable.Drawable? {
        val value = android.util.TypedValue()
        theme.resolveAttribute(android.R.attr.selectableItemBackgroundBorderless, value, true)
        return if (value.resourceId != 0) resources.getDrawable(value.resourceId, theme) else null
    }

    private fun withAlpha(color: Int, alpha: Int): Int =
        Color.argb(alpha, Color.red(color), Color.green(color), Color.blue(color))

    private fun snoozeUpdate(info: UpdateInfo) {
        updatePrefs().edit()
            .putLong("dismissed_code", info.versionCode)
            .putLong("dismissed_at", System.currentTimeMillis())
            .apply()
    }

    private fun openDownloadPage() {
        runCatching { startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("$SERVER_ORIGIN/telecharger"))) }
            .onFailure { Toast.makeText(this, "Impossible d’ouvrir la page de téléchargement.", Toast.LENGTH_LONG).show() }
    }

    /** Met à jour sans quitter l'application : téléchargement puis écran d'installation Android. */
    private fun installUpdate(info: UpdateInfo) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && !packageManager.canRequestPackageInstalls()) {
            pendingUpdate = info
            AlertDialog.Builder(this)
                .setTitle("Autoriser l’installation")
                .setMessage("C’est la première fois : ORACXPRED doit être autorisée à installer une application. Ce réglage ne se demande qu’une fois, les mises à jour suivantes se feront en un seul geste.")
                .setNegativeButton("Plus tard") { _, _ -> pendingUpdate = null }
                .setOnCancelListener { pendingUpdate = null }
                .setPositiveButton("Autoriser") { _, _ ->
                    val settings = Intent(
                        Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                        Uri.parse("package:$packageName"),
                    )
                    runCatching { startActivityForResult(settings, REQUEST_INSTALL_UPDATE) }
                        .onFailure {
                            pendingUpdate = null
                            openDownloadPage()
                        }
                }
                .show()
            return
        }
        downloadUpdateApk(info)
    }

    private fun downloadUpdateApk(info: UpdateInfo) {
        updateDialog?.dismiss()
        updateDialog = null
        runCatching { updateProgress?.dismiss() }
        updateProgress = null
        if (isFinishing || isDestroyed || updateExecutor.isShutdown) return
        val bar = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
            max = 100
            isIndeterminate = true
            progressTintList = android.content.res.ColorStateList.valueOf(palette.accent)
            progressBackgroundTintList = android.content.res.ColorStateList.valueOf(palette.field)
            indeterminateTintList = android.content.res.ColorStateList.valueOf(palette.accent)
        }
        val percentLabel = label("…", 28f, palette.text, bold = true)
        val sizeLabel = label("", 11f, palette.muted)
        val detailView = label("Préparation du téléchargement…", 11.5f, palette.muted)
        val downloadId = ++updateDownloadId
        var dialog: Dialog? = null
        dialog = updateCardDialog("ORACXPRED ${info.version}") { body ->
            body.addView(bar, LinearLayout.LayoutParams(-1, dp(8)).apply { topMargin = dp(4) })
            val numbers = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.BOTTOM
            }
            numbers.addView(percentLabel, LinearLayout.LayoutParams(0, -2, 1f))
            numbers.addView(sizeLabel, LinearLayout.LayoutParams(-2, -2).apply { bottomMargin = dp(6) })
            body.addView(numbers, fullWidth().also { it.topMargin = dp(10) })
            body.addView(detailView, fullWidth().also { it.topMargin = dp(2) })
            body.addView(textButton("Annuler", palette.muted) {
                updateDownloadId++
                updateProgress = null
                dialog?.dismiss()
            }, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(4) })
        }
        // Un appui à côté ne doit pas laisser croire que le téléchargement s'arrête.
        dialog?.setCancelable(false)
        dialog?.setCanceledOnTouchOutside(false)
        dialog?.show()
        updateProgress = dialog
        runCatching {
            updateExecutor.execute {
                var lastSampleAt = System.nanoTime()
                var lastSampleBytes = 0L
                var speed = 0.0
                val outcome = runCatching {
                    fetchUpdateApk(downloadId, info) { percent, written, total, status ->
                        val now = System.nanoTime()
                        val elapsed = (now - lastSampleAt) / 1_000_000_000.0
                        if (elapsed >= 0.5) {
                            val instant = (written - lastSampleBytes) / elapsed
                            if (instant > 0) speed = if (speed <= 0.0) instant else speed * 0.55 + instant * 0.45
                            lastSampleAt = now
                            lastSampleBytes = written
                        }
                        val speedText = if (speed > 0.0 && (percent ?: 0) < 100) {
                            String.format(java.util.Locale.FRANCE, " · %.1f Mo/s", speed / 1_048_576.0)
                        } else {
                            ""
                        }
                        mainHandler.post {
                            if (downloadId != updateDownloadId) return@post
                            if (percent == null) {
                                bar.isIndeterminate = true
                            } else {
                                bar.isIndeterminate = false
                                bar.progress = percent
                            }
                            percentLabel.text = if (percent == null) "…" else "$percent %"
                            sizeLabel.text = when {
                                total > 0 -> String.format(
                                    java.util.Locale.FRANCE, "%.1f / %.1f Mo", written / 1_048_576.0, total / 1_048_576.0
                                )
                                written > 0 -> String.format(java.util.Locale.FRANCE, "%.1f Mo reçus", written / 1_048_576.0)
                                else -> ""
                            }
                            detailView.text = (status ?: "Téléchargement sécurisé…") + speedText
                        }
                    }
                }
                mainHandler.post {
                    if (downloadId != updateDownloadId || isFinishing || isDestroyed) return@post
                    updateProgress?.dismiss()
                    updateProgress = null
                    outcome.fold(
                        onSuccess = { launchUpdateInstaller(it) },
                        onFailure = { showUpdateFailure(it.message ?: "Téléchargement impossible.", info) },
                    )
                }
            }
        }.onFailure {
            runCatching { updateProgress?.dismiss() }
            updateProgress = null
            if (!isFinishing && !isDestroyed) {
                Toast.makeText(this, "Impossible de démarrer le téléchargement.", Toast.LENGTH_LONG).show()
            }
        }
    }

    /**
     * Télécharge l'APK dans le stockage privé de l'application.
     *
     * Le fichier est d'abord écrit dans un .part : une coupure réseau peut être
     * reprise avec HTTP Range, et Android ne voit jamais un APK à moitié écrit.
     */
    private fun fetchUpdateApk(
        downloadId: Int,
        info: UpdateInfo,
        onProgress: (percent: Int?, written: Long, total: Long, status: String?) -> Unit,
    ): File {
        val directory = File(filesDir, UPDATE_DIRECTORY).apply { mkdirs() }
        val safeVersion = info.version.filter { it.isDigit() || it == '.' }.trim('.')
            .ifBlank { info.versionCode.toString() }
        val target = File(directory, "oracxpred-$safeVersion.apk")
        val part = File(directory, target.name + ".part")
        directory.listFiles()?.forEach { file ->
            if (file.name != target.name && file.name != part.name) runCatching { file.delete() }
        }
        // Une mise à jour déjà téléchargée et valide s'installe sans réseau.
        if (target.isFile) {
            if (verifyUpdateApk(target, info) == null) return target
            runCatching { target.delete() }
        }

        var resumeFrom = if (part.isFile) part.length() else 0L
        onProgress(
            null, resumeFrom, 0L,
            if (resumeFrom > 0) "Reprise du téléchargement…" else "Connexion au serveur…",
        )
        var connection = openUpdateConnection(info, resumeFrom)
        var code = connection.responseCode
        if (resumeFrom > 0 && code == 416) { // Range non satisfaisable : on repart de zéro.
            connection.disconnect()
            runCatching { part.delete() }
            resumeFrom = 0
            connection = openUpdateConnection(info, 0)
            code = connection.responseCode
        }
        var append = false
        when {
            code == HttpURLConnection.HTTP_PARTIAL && resumeFrom > 0 -> append = true
            code in 200..299 -> {
                if (resumeFrom > 0) {
                    runCatching { part.delete() }
                    resumeFrom = 0
                }
            }
            else -> {
                connection.disconnect()
                error("Le serveur n’a pas fourni l’installateur (code $code).")
            }
        }
        val contentType = connection.contentType.orEmpty().lowercase()
        if (contentType.contains("text/html") || contentType.contains("application/json")) {
            connection.disconnect()
            error("Le serveur a renvoyé une page au lieu de l’installateur. Réessayez plus tard.")
        }
        val contentLength = if (Build.VERSION.SDK_INT >= 24) {
            connection.contentLengthLong
        } else {
            connection.contentLength.toLong()
        }
        val total = if (contentLength > 0) {
            if (append) resumeFrom + contentLength else contentLength
        } else {
            0L
        }
        var written = resumeFrom
        var reported = -1L
        try {
            FileOutputStream(part, append).use { output ->
                connection.inputStream.use { input ->
                    val buffer = ByteArray(64 * 1024)
                    while (true) {
                        if (downloadId != updateDownloadId) error("Téléchargement annulé.")
                        val count = input.read(buffer)
                        if (count < 0) break
                        output.write(buffer, 0, count)
                        written += count
                        if (written - reported >= 128 * 1024) {
                            reported = written
                            val percent = if (total > 0) {
                                ((written * 100) / total).toInt().coerceIn(0, 99)
                            } else {
                                null
                            }
                            onProgress(percent, written, total, null)
                        }
                    }
                }
            }
            if (total > 0 && written != total) {
                error("Téléchargement incomplet. Touchez Réessayer pour reprendre.")
            }
            val problem = verifyUpdateApk(part, info)
            if (problem != null) {
                runCatching { part.delete() }
                error(problem)
            }
            if (target.exists()) target.delete()
            if (!part.renameTo(target)) {
                part.copyTo(target, overwrite = true)
                part.delete()
            }
            onProgress(100, if (total > 0) total else written, total, "Installateur prêt")
            return target
        } catch (error: Throwable) {
            // Un téléchargement annulé ne doit pas laisser de fichier partiel.
            if (downloadId != updateDownloadId) runCatching { part.delete() }
            throw error
        } finally {
            connection.disconnect()
        }
    }

    private fun openUpdateConnection(info: UpdateInfo, resumeFrom: Long): HttpURLConnection {
        val separator = if ('?' in info.downloadUrl) '&' else '?'
        // Le paramètre v force un nouveau téléchargement quand le serveur publie
        // un APK différent derrière la même URL.
        val url = URL("${info.downloadUrl}${separator}v=${info.versionCode}")
        return (url.openConnection() as HttpURLConnection).apply {
            connectTimeout = 20_000
            readTimeout = 60_000
            instanceFollowRedirects = true
            useCaches = false
            setRequestProperty("User-Agent", "ORACXPRED-Android/${installedVersionName()}")
            setRequestProperty("Accept", "application/vnd.android.package-archive, application/octet-stream, application/zip")
            // Render peut compresser une réponse : un APK récupéré en gzip serait corrompu.
            setRequestProperty("Accept-Encoding", "identity")
            setRequestProperty("Cache-Control", "no-cache")
            if (resumeFrom > 0) setRequestProperty("Range", "bytes=$resumeFrom-")
        }
    }

    /**
     * Vérifie l'APK avant de confier le fichier à Android : taille, empreinte
     * SHA-256, nom de paquet, code de version et certificat de signature.
     */
    private fun verifyUpdateApk(file: File, info: UpdateInfo): String? {
        if (!file.isFile || file.length() < 1024) return "Le fichier téléchargé est vide ou incomplet."
        if (info.sizeBytes > 0 && file.length() != info.sizeBytes) {
            return "La taille du fichier ne correspond pas à celle annoncée par le serveur."
        }
        if (!info.sha256.isNullOrBlank() && !sha256(file).equals(info.sha256, ignoreCase = true)) {
            return "L’empreinte de l’installateur est incorrecte. La mise à jour a été annulée."
        }
        val archive = packageManager.getPackageArchiveInfo(file.absolutePath, packageInfoFlags())
            ?: return "Android ne reconnaît pas ce fichier comme une application."
        if (archive.packageName != packageName) return "Cet installateur ne correspond pas à ORACXPRED."
        val archiveCode = if (Build.VERSION.SDK_INT >= 28) {
            archive.longVersionCode
        } else {
            @Suppress("DEPRECATION") archive.versionCode.toLong()
        }
        if (info.versionCode > 0 && archiveCode != info.versionCode) {
            return "La version téléchargée ($archiveCode) ne correspond pas à celle annoncée (${info.versionCode})."
        }
        if (!sameSigningCertificate(archive)) {
            return "La signature de cette mise à jour ne correspond pas à l’application installée. Téléchargez-la depuis le site officiel."
        }
        return null
    }

    private fun packageInfoFlags(): Int {
        @Suppress("DEPRECATION")
        return if (Build.VERSION.SDK_INT >= 28) PackageManager.GET_SIGNING_CERTIFICATES else PackageManager.GET_SIGNATURES
    }

    private fun sameSigningCertificate(archive: PackageInfo): Boolean {
        val installed = runCatching {
            packageManager.getPackageInfo(packageName, packageInfoFlags())
        }.getOrNull() ?: return false
        val installedDigests = signingDigests(installed)
        return installedDigests.isNotEmpty() && signingDigests(archive).any { it in installedDigests }
    }

    @Suppress("DEPRECATION")
    private fun signingDigests(info: PackageInfo): Set<String> {
        val signatures = if (Build.VERSION.SDK_INT >= 28) {
            val signing = info.signingInfo ?: return emptySet()
            if (signing.hasMultipleSigners()) signing.apkContentsSigners else signing.signingCertificateHistory
        } else {
            info.signatures ?: return emptySet()
        }
        return signatures.mapNotNull { signature ->
            runCatching {
                MessageDigest.getInstance("SHA-256").digest(signature.toByteArray())
                    .joinToString("") { byte -> "%02x".format(byte) }
            }.getOrNull()
        }.toSet()
    }

    private fun sha256(file: File): String {
        val digest = MessageDigest.getInstance("SHA-256")
        file.inputStream().use { input ->
            val buffer = ByteArray(64 * 1024)
            while (true) {
                val count = input.read(buffer)
                if (count < 0) break
                digest.update(buffer, 0, count)
            }
        }
        return digest.digest().joinToString("") { byte -> "%02x".format(byte) }
    }

    private fun formatUpdateSize(bytes: Long): String {
        if (bytes <= 0) return ""
        val mega = bytes / 1_048_576.0
        return if (mega >= 0.1) {
            String.format(java.util.Locale.FRANCE, "%.1f Mo", mega)
        } else {
            "${(bytes / 1024).coerceAtLeast(1)} Ko"
        }
    }

    private fun showUpdateFailure(message: String, info: UpdateInfo) {
        if (isFinishing || isDestroyed) return
        var dialog: Dialog? = null
        dialog = updateCardDialog("Téléchargement interrompu") { body ->
            body.addView(label(message, 12.5f, palette.muted))
            body.addView(actionButton("Réessayer") {
                dialog?.dismiss()
                installUpdate(info)
            }, LinearLayout.LayoutParams(-1, dp(50)).apply { topMargin = dp(18) })
            val footer = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER
            }
            footer.addView(textButton("Plus tard", palette.muted) { dialog?.dismiss() },
                LinearLayout.LayoutParams(0, -2, 1f))
            footer.addView(textButton("Ouvrir le site", palette.accentDark) {
                dialog?.dismiss()
                openDownloadPage()
            }, LinearLayout.LayoutParams(0, -2, 1f))
            body.addView(footer, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(2) })
        }
        dialog?.show()
    }

    private fun launchUpdateInstaller(file: File) {
        val uri = runCatching { FileProvider.getUriForFile(this, "$packageName.fileprovider", file) }.getOrNull()
        if (uri == null) {
            openDownloadPage()
            Toast.makeText(this, "Installation depuis le site pour cette version.", Toast.LENGTH_LONG).show()
            return
        }
        runCatching {
            startActivity(Intent(Intent.ACTION_VIEW).apply {
                setDataAndType(uri, "application/vnd.android.package-archive")
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            })
        }.onFailure {
            openDownloadPage()
            Toast.makeText(this, "Impossible d’ouvrir l’installateur.", Toast.LENGTH_LONG).show()
        }
    }

    /** Vérification manuelle depuis les paramètres, même si la mise à jour a été remise à plus tard. */
    private fun checkAppUpdateManually() {
        request("Vérification de la mise à jour…", { api.get("/api/app/config") }) { result ->
            val info = latestUpdate(result)
            if (!result.ok || info == null) {
                Toast.makeText(this, result.errorMessage("Impossible de vérifier la mise à jour. Réessayez plus tard."), Toast.LENGTH_LONG).show()
                return@request
            }
            val now = System.currentTimeMillis()
            updatePrefs().edit()
                .putLong("last_check_at", now)
                .putLong("last_attempt_at", now)
                .apply()
            if (info.versionCode > installedVersionCode()) {
                showUpdateDialog(info)
            } else {
                AlertDialog.Builder(this)
                    .setTitle("Application à jour")
                    .setMessage("ORACXPRED ${installedVersionName()} est la version la plus récente (publiée : ${info.version}).")
                    .setPositiveButton("Fermer", null)
                    .show()
            }
        }
    }

    private fun showSettings() {
        if (!hasSession()) { showLogin("Connectez-vous pour accéder aux paramètres de votre compte."); return }
        updateNavActive("profile")
        noteScreen("settings") { showSettings() }
        clearContent()
        sectionTitle("Paramètres et sécurité", "Apparence, alertes, mot de passe et session")
        content.addView(actionGroup(listOf(
            menuRow(R.drawable.ic_trophy, "Résultats", "Scores récents et vérification des coupons") { showResults() },
            menuRow(R.drawable.ic_help, "Tutoriel de prise en main", "Revoir la visite guidée") { launchTutorial() },
            menuRow(R.drawable.ic_theme, "Apparence", "Thème · ${themeModeLabel()}") { showThemeDialog("settings") },
            menuRow(R.drawable.ic_update, "Vérifier la mise à jour", "Version installée · ${installedVersionName()}") { checkAppUpdateManually() },
            menuRow(R.drawable.ic_bell, "Alertes ORACXPRED", "Choisir les notifications dans Android") {
                NotificationHelper.openNotificationSettings(this)
            },
            menuRow(
                R.drawable.ic_bolt,
                "Démarrage automatique",
                if (BackgroundReliability.batteryOptimized(this)) "Batterie limitée · autoriser l’arrière-plan"
                else "Reprend seul après un redémarrage"
            ) { showAutoStartDialog() },
            menuRow(R.drawable.ic_person, "Informations du compte", "Nom, e-mail et photo") { openPortal("/profile") },
            menuRow(R.drawable.ic_shield, "Mot de passe", "Modifier depuis Mon profil") { openPortal("/profile") },
        )), fullWidth().also { it.bottomMargin = dp(16) })
        val version = installedVersionName()
        content.addView(messageCard("ORACXPRED Android · version $version\nVos données restent liées à votre compte ORACXPRED."), fullWidth().also { it.bottomMargin = dp(14) })
        content.addView(dangerButton("Se déconnecter") { logout() }, fullWidth())
    }

    private fun showAutoStartDialog() {
        val limited = BackgroundReliability.batteryOptimized(this)
        AlertDialog.Builder(this)
            .setTitle("Démarrage automatique")
            .setMessage(
                "ORACXPRED doit pouvoir se rallumer seul, comme WhatsApp, même si " +
                "personne ne l’ouvre après un redémarrage.\n\n" +
                "1. Autorisez ORACXPRED dans le gestionnaire de démarrage automatique " +
                "du téléphone (sur Infinix et TECNO : Phone Master → Démarrage automatique).\n" +
                "2. Choisissez « Ne pas optimiser » pour la batterie.\n" +
                "3. Verrouillez ORACXPRED dans les applications récentes (icône cadenas).\n\n" +
                if (limited) "État : la batterie limite encore l’application."
                else "État : la batterie autorise déjà l’application en arrière-plan."
            )
            .setPositiveButton("Démarrage auto") { _, _ -> BackgroundReliability.openAutoStartSettings(this) }
            .setNeutralButton("Batterie") { _, _ -> BackgroundReliability.openBatterySettings(this) }
            .setNegativeButton("Fermer", null)
            .show()
    }

    private fun showResults(tab: String = "scores", dayOffset: Int = 0,
                            league: String = "Toutes", query: String = "") {
        if (!hasSession()) { showLogin("Connectez-vous pour consulter les résultats."); return }
        updateNavActive("profile")
        noteScreen("results") { showResults(tab, dayOffset, league, query) }
        clearContent()
        sectionTitle("Résultats", "Scores récents et vérification des coupons")

        val tabs = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        tabs.addView(
            (if (tab == "scores") actionButton("Scores") { showResults("scores", dayOffset, league, query) }
             else secondaryButton("Scores") { showResults("scores", dayOffset, league, query) }),
            LinearLayout.LayoutParams(0, dp(48), 1f))
        tabs.addView(
            (if (tab == "coupons") actionButton("Mes coupons") { showResults("coupons") }
             else secondaryButton("Mes coupons") { showResults("coupons") }),
            LinearLayout.LayoutParams(0, dp(48), 1f).apply { leftMargin = dp(8) })
        content.addView(tabs, fullWidth().also { it.bottomMargin = dp(14) })

        if (tab == "coupons") showResultsCoupons() else showResultsScores(dayOffset, league, query)
    }

    private fun showResultsScores(dayOffset: Int, league: String, query: String) {
        val calendar = java.util.Calendar.getInstance()
        calendar.add(java.util.Calendar.DAY_OF_YEAR, -dayOffset)
        val day = java.text.SimpleDateFormat("yyyy-MM-dd", java.util.Locale.US).format(calendar.time)

        val dayRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        dayRow.addView(
            (if (dayOffset == 0) actionButton("Aujourd'hui") { showResults("scores", 0, league, query) }
             else secondaryButton("Aujourd'hui") { showResults("scores", 0, league, query) }),
            LinearLayout.LayoutParams(0, dp(46), 1f))
        dayRow.addView(
            (if (dayOffset == 1) actionButton("Hier") { showResults("scores", 1, league, query) }
             else secondaryButton("Hier") { showResults("scores", 1, league, query) }),
            LinearLayout.LayoutParams(0, dp(46), 1f).apply { leftMargin = dp(8) })
        content.addView(dayRow, fullWidth().also { it.bottomMargin = dp(10) })

        val search = inputField().apply {
            hint = "Rechercher une équipe ou une ligue"
            setText(query)
            setSingleLine(true)
        }
        content.addView(search, fullWidth().also { it.bottomMargin = dp(8) })
        val actions = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        actions.addView(secondaryButton("Rechercher") {
            showResults("scores", dayOffset, league, search.text.toString().trim())
        }, LinearLayout.LayoutParams(0, dp(46), 1f))
        actions.addView(secondaryButton("Actualiser") {
            showResults("scores", dayOffset, league, query)
        }, LinearLayout.LayoutParams(0, dp(46), 1f).apply { leftMargin = dp(8) })
        content.addView(actions, fullWidth().also { it.bottomMargin = dp(10) })

        val filterHost = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        content.addView(filterHost, fullWidth())
        val listHost = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        content.addView(listHost, fullWidth())

        val params = buildList {
            add("date=$day")
            if (league != "Toutes") add("league=${URLEncoder.encode(league, "UTF-8")}")
            if (query.isNotBlank()) add("q=${URLEncoder.encode(query, "UTF-8")}")
        }.joinToString("&")
        request("Chargement des résultats…", { api.get("/api/results?$params") }) { result ->
            val json = result.jsonOrNull()
            if (!result.ok || json?.optBoolean("success") != true) {
                listHost.addView(messageCard(result.errorMessage("Résultats indisponibles.")),
                    fullWidth().also { it.topMargin = dp(8) })
                return@request
            }
            val leagues = json.optJSONArray("leagues")?.let { array ->
                (0 until array.length()).mapNotNull { array.optString(it).takeIf(String::isNotBlank) }
            } ?: emptyList()
            if (league != "Toutes" && leagues.none { it == league }) {
                // La ligue filtrée n'existe pas dans ce jour : on revient à toutes.
                showResults("scores", dayOffset, "Toutes", query)
                return@request
            }
            val spinnerItems = listOf("Toutes") + leagues
            val leagueSpinner = spinner(spinnerItems, "Filtrer par ligue")
            leagueSpinner.setSelection(spinnerItems.indexOf(league).coerceAtLeast(0))
            filterHost.addView(leagueSpinner, fullWidth().also { it.bottomMargin = dp(6) })
            filterHost.addView(secondaryButton("Appliquer cette ligue") {
                showResults("scores", dayOffset, leagueSpinner.selectedItem?.toString() ?: "Toutes", query)
            }, fullWidth().also { it.bottomMargin = dp(10) })

            val counts = json.optJSONObject("counts") ?: JSONObject()
            val rows = json.optJSONArray("results") ?: JSONArray()
            val truncated = counts.optInt("truncated")
            val meta = "Source : API résultats · ${counts.optInt("total")} match(s) terminé(s)" +
                if (truncated > 0) " · $truncated plus ancien(s) non affiché(s)" else ""
            listHost.addView(label(meta, 11f, MUTED).withMargin(bottom = 8))
            if (rows.length() == 0) {
                listHost.addView(messageCard(
                    if (query.isNotBlank() || league != "Toutes") "Aucun résultat ne correspond à ces filtres."
                    else "Aucun résultat pour cette date."))
                return@request
            }
            for (i in 0 until rows.length()) {
                val item = rows.optJSONObject(i) ?: continue
                val time = item.optString("kickoff").substringAfter('T', "").take(5)
                val savedTime = item.optString("saved_at").substringAfter('T', "").take(5)
                val ht = item.optInt("ht_home", -1)
                val htText = if (ht >= 0) " · mi-temps $ht – ${item.optInt("ht_away", 0)}" else ""
                val card = cardColumn()
                val header = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
                header.addView(label(item.optString("league"), 11f, MUTED),
                    LinearLayout.LayoutParams(0, -2, 1f))
                header.addView(label("TERMINÉ", 10f, MUTED, bold = true))
                card.addView(header)
                val scoreRow = LinearLayout(this).apply {
                    orientation = LinearLayout.HORIZONTAL
                    gravity = Gravity.CENTER_VERTICAL
                }
                val home = item.optString("home")
                val away = item.optString("away")
                scoreRow.addView(
                    label(home, 14f, WHITE, bold = true).apply { gravity = Gravity.END },
                    LinearLayout.LayoutParams(0, -2, 1f))
                scoreRow.addView(
                    label("${item.optInt("home_score")} – ${item.optInt("away_score")}", 20f,
                        WHITE, bold = true).apply { gravity = Gravity.CENTER },
                    LinearLayout.LayoutParams(dp(74), -2))
                scoreRow.addView(label(away, 14f, WHITE, bold = true),
                    LinearLayout.LayoutParams(0, -2, 1f))
                card.addView(scoreRow, fullWidth().also { it.topMargin = dp(8) })
                card.addView(label("$time$htText", 11f, MUTED).withMargin(top = 6))
                card.isClickable = true
                card.setOnClickListener {
                    AlertDialog.Builder(this)
                        .setTitle("${item.optString("home")} – ${item.optString("away")}")
                        .setMessage("${item.optString("league")}\n" +
                            "Score : ${item.optInt("home_score")} – ${item.optInt("away_score")}\n" +
                            "Coup d'envoi : $time$htText\n" +
                            (if (item.optString("state") == "final")
                                "État : terminé (score final)\n"
                             else "État : terminé (score relevé à $savedTime)\n") +
                            "Identifiant : ${item.optString("id")}")
                        .setPositiveButton("Fermer", null).show()
                }
                listHost.addView(card, fullWidth().also { it.bottomMargin = dp(8) })
            }
        }
    }

    private fun showResultsCoupons() {
        request("Chargement des coupons…", { api.get("/api/results/coupons?limit=10") }) { result ->
            val json = result.jsonOrNull()
            if (!result.ok || json?.optBoolean("success") != true) {
                content.addView(messageCard(result.errorMessage("Coupons indisponibles.")),
                    fullWidth().also { it.topMargin = dp(8) })
                return@request
            }
            val coupons = json.optJSONArray("coupons") ?: JSONArray()
            content.addView(secondaryButton("Actualiser") { showResults("coupons") },
                fullWidth().also { it.bottomMargin = dp(10) })
            content.addView(messageCard("Chaque coupon est réglé sur un score prouvé. La source indique d'où vient la preuve : flux 888Starz, API résultats ou archive locale. Une correction par total le plus élevé est signalée."),
                fullWidth().also { it.bottomMargin = dp(10) })
            if (coupons.length() == 0) {
                content.addView(messageCard("Aucun coupon enregistré pour ce compte."))
                return@request
            }
            for (i in 0 until coupons.length()) {
                val coupon = coupons.optJSONObject(i) ?: continue
                val card = cardColumn()
                val header = LinearLayout(this).apply {
                    orientation = LinearLayout.HORIZONTAL
                    gravity = Gravity.CENTER_VERTICAL
                }
                header.addView(label(coupon.optString("code"), 15f, WHITE, bold = true),
                    LinearLayout.LayoutParams(0, -2, 1f))
                header.addView(label(couponStatusLabel(coupon.optString("status")), 10f,
                    couponStatusColor(coupon.optString("status")), bold = true))
                card.addView(header)
                val createdRaw = coupon.optString("created_at")
                val created = if (createdRaw.length >= 16)
                    createdRaw.substring(0, 10) + " · " + createdRaw.substring(11, 16) else createdRaw
                card.addView(label("Créé le $created · ${coupon.optInt("match_count")} sélection(s)",
                    11f, MUTED).withMargin(top = 4))

                val picks = coupon.optJSONArray("picks") ?: JSONArray()
                for (j in 0 until picks.length()) {
                    val pick = picks.optJSONObject(j) ?: continue
                    val box = LinearLayout(this).apply {
                        orientation = LinearLayout.VERTICAL
                        setPadding(dp(12), dp(10), dp(12), dp(10))
                        background = softBox(12)
                    }
                    box.addView(label("${pick.optString("home")} – ${pick.optString("away")}",
                        13f, WHITE, bold = true))
                    val finished = pick.optBoolean("finished")
                    val score = if (pick.isNull("home_score") || pick.isNull("away_score"))
                        "Score indisponible"
                    else "${pick.optInt("home_score")} – ${pick.optInt("away_score")}"
                    box.addView(label("$score · ${if (finished) "Terminé" else "En attente"} · ${pick.optString("source")}",
                        12f, if (finished) LIME else MUTED).withMargin(top = 4))
                    box.addView(label("${pick.optString("market")} · ${pick.optString("selection")} · ${pickStatusLabel(pick.optString("status"))}",
                        11f, MUTED).withMargin(top = 4))
                    if (pick.optBoolean("corrected")) {
                        val from = pick.optJSONArray("corrected_from")
                        val to = pick.optJSONArray("corrected_to")
                        if (from != null && to != null && from.length() == 2 && to.length() == 2) {
                            box.addView(label("Corrigé par le total le plus élevé : ${from.optInt(0)}-${from.optInt(1)} → ${to.optInt(0)}-${to.optInt(1)}",
                                11f, ACCENT_DARK, bold = true).withMargin(top = 4))
                        }
                    }
                    val evidence = pick.optJSONArray("evidence")
                    if (evidence != null && evidence.length() > 0) {
                        val lines = (0 until evidence.length())
                            .mapNotNull { evidence.optString(it).takeIf(String::isNotBlank) }
                        box.addView(secondaryButton("Voir la preuve") {
                            AlertDialog.Builder(this)
                                .setTitle("Preuve du score")
                                .setMessage("${pick.optString("home")} – ${pick.optString("away")}\n\n" +
                                    lines.joinToString("\n"))
                                .setPositiveButton("Fermer", null).show()
                        }, fullWidth().also { it.topMargin = dp(8) })
                    }
                    card.addView(box, fullWidth().also { it.topMargin = dp(8) })
                }
                content.addView(card, fullWidth().also { it.bottomMargin = dp(10) })
            }
        }
    }

    private fun pickStatusLabel(status: String): String = when (status) {
        "won" -> "gagnée"
        "lost" -> "perdue"
        "pending" -> "en attente"
        "void" -> "annulée"
        "half_won" -> "demi-gagnée"
        "half_lost" -> "demi-perdue"
        "unverifiable" -> "non vérifiable"
        "review_required" -> "en revue"
        "unknown" -> "inconnue"
        else -> status.ifBlank { "en attente" }
    }

    private fun couponStatusLabel(status: String): String = when (status) {
        "won" -> "GAGNÉ"
        "lost" -> "PERDU"
        "pending" -> "EN ATTENTE"
        "void" -> "ANNULÉ"
        "half_won" -> "DEMI-GAGNÉ"
        "half_lost" -> "DEMI-PERDU"
        "unverifiable" -> "NON VÉRIFIABLE"
        "review_required" -> "EN REVUE"
        else -> status.uppercase(java.util.Locale.FRENCH).ifBlank { "EN ATTENTE" }
    }

    private fun couponStatusColor(status: String): Int = when (status) {
        "won", "half_won" -> LIME
        "lost", "half_lost" -> DANGER
        "unverifiable", "review_required" -> ACCENT_DARK
        else -> MUTED
    }

    private fun showCollectorStats() {
        request("Chargement des statistiques du collecteur…", { api.get("/api/collecte-stats") }) { result ->
            val data = result.jsonOrNull()?.optJSONObject("data")
            clearContent(); sectionTitle("Collecte des matchs", "Indicateurs fournis par le service du site")
            if (data == null) content.addView(messageCard(result.errorMessage("Statistiques indisponibles.")))
            else {
                val statuses = data.optJSONObject("by_status") ?: JSONObject()
                content.addView(messageCard("${data.optInt("total_matches")} matchs collectés · ${data.optInt("last_24h")} dans les dernières 24 h\nEn attente ${statuses.optInt("en_attente")} · en cours ${statuses.optInt("en_cours")} · terminés ${statuses.optInt("termine")} · annulés ${statuses.optInt("annule")}\nSource de statistiques simulée du collecteur."))
            }
        }
    }

    private fun showDeveloperPage() {
        updateNavActive("profile")
        noteScreen("developer") { showDeveloperPage() }
        clearContent()
        sectionTitle("Développeur", "Présentation du créateur du système ORACXPRED")
        val portrait = ImageView(this).apply {
            setImageResource(com.oracxpred.android.R.drawable.developer_photo)
            adjustViewBounds = true
            scaleType = ImageView.ScaleType.CENTER_CROP
            setBackgroundColor(SOFT)
            contentDescription = "Portrait de SOLITAIRE HACK, créateur du système ORACXPRED"
        }
        val portraitHeight = if (resources.configuration.orientation == Configuration.ORIENTATION_LANDSCAPE) dp(220) else dp(330)
        content.addView(portrait, fullWidth().apply { height = portraitHeight })
        content.addView(label("SOLITAIRE HACK 🇨🇮", 24f, LIME, bold = true).withMargin(top = 16, bottom = 6))
        content.addView(label("L’INFORMATIQUE EST MA PASSION\nLE FUTUR NOUS SERA FAVORABLE\n\nSigné SOLITAIRE HACK 🇨🇮", 15f, WHITE).withMargin(bottom = 14))
        content.addView(actionButton("WhatsApp · +225 01 00 15 05 93") {
            val uri = Uri.parse("https://wa.me/2250100150593")
            runCatching { startActivity(Intent(Intent.ACTION_VIEW, uri)) }
        }, fullWidth().also { it.bottomMargin = dp(8) })
        content.addView(actionButton("Appeler · +225 01 00 15 05 93") {
            runCatching { startActivity(Intent(Intent.ACTION_DIAL, Uri.parse("tel:+2250100150593"))) }
        }, fullWidth().also { it.bottomMargin = dp(8) })
        content.addView(actionButton("Appeler · +225 05 76 45 98 75") {
            runCatching { startActivity(Intent(Intent.ACTION_DIAL, Uri.parse("tel:+2250576459875"))) }
        }, fullWidth())
        content.addView(secondaryButton("Vérifier l’API mobile") {
            request("Vérification de l’API…", { api.get("/api/app/config") }) { result ->
                val config = result.jsonOrNull()?.optJSONObject("config")
                if (!result.ok || config == null) {
                    Toast.makeText(this, result.errorMessage("API mobile indisponible."), Toast.LENGTH_LONG).show()
                    return@request
                }
                val features = config.optJSONObject("features")
                fun flag(name: String) = if (features?.optBoolean(name) == true) "oui" else "non"
                AlertDialog.Builder(this)
                    .setTitle("API mobile ORACXPRED")
                    .setMessage("Version ${config.optString("version", "—")}\n" +
                        "Notifications : ${flag("notifications")}\n" +
                        "Suivi des matchs : ${flag("match_following")}\n" +
                        "Historique des coupons : ${flag("coupon_history")}\n" +
                        "Photo de profil : ${flag("profile_photo")}\n" +
                        "Administration : ${flag("admin")}")
                    .setPositiveButton("Fermer", null)
                    .show()
            }
        }, fullWidth().also { it.topMargin = dp(8) })
    }

    private fun showNotifications() {
        updateNavActive("profile")
        messageDetailOpen = false
        noteScreen("notifications") { showNotifications() }
        clearContent()
        sectionTitle("Messages", "Résultats, coupons, compte et annonces")
        if (!hasSession()) {
            content.addView(messageCard("Connectez-vous pour consulter vos messages et activer le suivi des matchs."), fullWidth().also { it.bottomMargin = dp(9) })
            content.addView(actionButton("Se connecter") { showLogin("Connectez-vous pour consulter vos messages.") }, fullWidth().also { it.bottomMargin = dp(8) })
            content.addView(secondaryButton("Créer un compte") { showRegister() }, fullWidth())
            return
        }

        val allMessages = ArrayList<JSONObject>()
        var activeFilter = "all"
        val listHost = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val unreadView = label("—", 30f, LIME, bold = true).apply { gravity = Gravity.CENTER }
        val unreadCaption = label("non lus", 11f, MUTED).apply { gravity = Gravity.CENTER }

        fun renderList() {
            listHost.removeAllViews()
            val visible = allMessages.filter { row ->
                when (activeFilter) {
                    "unread" -> !row.optBoolean("is_read", true)
                    "match", "coupon", "account", "update" -> messageCategory(row) == activeFilter
                    else -> true
                }
            }
            if (visible.isEmpty()) {
                listHost.addView(messageCard("Aucun message pour ce filtre."), fullWidth())
                return
            }
            visible.forEachIndexed { index, row ->
                val item = messageRow(row) {
                    val id = row.optInt("id", 0)
                    if (id > 0) showMessageDetail(id, row) else showNotifications()
                }
                listHost.addView(item, fullWidth().also { it.bottomMargin = dp(8) })
                item.riseIn(index)
            }
        }

        val inboxCard = cardColumn()
        val inboxRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        val countBox = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(18), dp(8), dp(18), dp(8))
            background = GradientDrawable().apply {
                setColor(SOFT_PURPLE)
                cornerRadius = dp(14).toFloat()
            }
        }
        countBox.addView(unreadView)
        countBox.addView(unreadCaption)
        inboxRow.addView(countBox, LinearLayout.LayoutParams(-2, -2))
        val inboxTexts = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(14), 0, 0, 0)
        }
        inboxTexts.addView(label("Boîte de réception", 17f, WHITE, bold = true))
        inboxTexts.addView(label("Messages du compte et alertes de suivi", 12f, MUTED).withMargin(top = 3))
        inboxRow.addView(inboxTexts, LinearLayout.LayoutParams(0, -2, 1f))
        inboxCard.addView(inboxRow, fullWidth())
        inboxCard.addView(secondaryButton("Tout marquer comme lu") {
            request("Mise à jour des messages…", {
                // Route JSON dédiée, avec repli sur l’ancienne route web.
                val apiResult = api.post("/api/notifications/read-all", JSONObject())
                if (apiResult.ok) apiResult else api.post("/notifications/read-all", JSONObject())
            }) { showNotifications() }
        }, fullWidth().also { it.topMargin = dp(12) })
        content.addView(inboxCard, fullWidth().also { it.bottomMargin = dp(10) })

        val filterHost = FlowRow(this)
        fun rebuildFilters() {
            filterHost.removeAllViews()
            listOf(
                "all" to "Tout",
                "unread" to "Non lus",
                "match" to "Matchs",
                "coupon" to "Coupons",
                "account" to "Compte",
                "update" to "Mises à jour"
            ).forEach { (key, text) ->
                filterHost.addView(filterChip(text, activeFilter == key) {
                    activeFilter = key
                    rebuildFilters()
                    renderList()
                })
            }
        }
        rebuildFilters()
        content.addView(filterHost, fullWidth().also { it.bottomMargin = dp(6) })

        listHost.addView(messageCard("Chargement des messages…"), fullWidth())
        content.addView(listHost, fullWidth().also { it.bottomMargin = dp(6) })

        var settingsShown = false
        val settingsHost = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            visibility = View.GONE
            addView(notificationSettingsCard(), fullWidth().also { it.topMargin = dp(10) })
        }
        content.addView(settingsHost, fullWidth())
        content.addView(actionGroup(listOf(
            menuRow(R.drawable.ic_settings, "Réglages des alertes", "Choisir les alertes reçues et les rappels") {
                settingsShown = !settingsShown
                settingsHost.visibility = if (settingsShown) View.VISIBLE else View.GONE
                if (settingsShown) settingsHost.riseIn()
            }
        )), fullWidth().also { it.topMargin = dp(6) })

        val generation = messagesSessionGeneration
        request("Chargement des messages…", {
            syncPushPreferences(NotificationStore(this))
            // Boîte de réception dédiée ; repli sur les anciennes routes.
            val inbox = api.get("/api/notifications/inbox?limit=100")
            val inboxJson = inbox.jsonOrNull()
            if (inbox.ok && inboxJson?.optBoolean("success") == true) {
                ApiResult(true, inbox.status, inboxJson.toString())
            } else {
                val events = api.get("/api/notifications/events?limit=100&order=desc")
                val eventsJson = events.jsonOrNull()
                if (events.ok && eventsJson?.optBoolean("success") == true) {
                    ApiResult(true, events.status, eventsJson.toString())
                } else api.get("/notifications/feed?page=1&per_page=50")
            }
        }) { result ->
            if (generation != messagesSessionGeneration) return@request
            val json = result.jsonOrNull()
            if (!result.ok || json == null || !json.optBoolean("success")) {
                listHost.removeAllViews()
                listHost.addView(messageCard(result.errorMessage("Messages indisponibles.")), fullWidth())
                return@request
            }
            val rows = json.optJSONArray("notifications") ?: json.optJSONArray("events") ?: JSONArray()
            allMessages.clear()
            for (i in 0 until rows.length()) {
                rows.optJSONObject(i)?.let { allMessages.add(it) }
            }
            // L'ancien flux d'événements est chronologique : la boîte affiche le récent en haut.
            if (json.has("events") && json.optString("order", "asc") != "desc") allMessages.reverse()
            var unread = json.optInt("unread_count", -1)
            if (unread < 0) unread = allMessages.count { !it.optBoolean("is_read", true) }
            unreadView.text = unread.toString()
            unreadCaption.text = if (unread == 1) "non lu" else "non lus"
            updateMessagesBadgeCount(unread)
            renderList()
        }
    }

    /** Fiche complète d'un message : lecture nette, date et action utile. */
    private fun showMessageDetail(notificationId: Int, preview: JSONObject? = null) {
        updateNavActive("profile")
        messageDetailOpen = true
        noteScreen("message:$notificationId") { showMessageDetail(notificationId, preview) }
        clearContent()
        sectionTitle("Message", "ORACXPRED · boîte de réception")
        if (notificationId <= 0) {
            content.addView(messageCard("Ce message n’est plus disponible."), fullWidth().also { it.topMargin = dp(4) })
            content.addView(secondaryButton("Retour aux messages") { showNotifications() }, fullWidth().also { it.topMargin = dp(10) })
            return
        }
        if (preview != null) {
            markMessageRead(notificationId)
            renderMessageDetail(preview)
            return
        }
        request("Ouverture du message…", { api.get("/api/notifications/$notificationId") }) { result ->
            val json = result.jsonOrNull()
            val item = json?.optJSONObject("notification")
            if (!result.ok || json?.optBoolean("success") != true || item == null) {
                content.addView(messageCard(result.errorMessage("Ce message n’est plus disponible.")), fullWidth().also { it.topMargin = dp(4) })
                content.addView(secondaryButton("Retour aux messages") { showNotifications() }, fullWidth().also { it.topMargin = dp(10) })
                return@request
            }
            markMessageRead(notificationId)
            renderMessageDetail(item)
        }
    }

    private fun renderMessageDetail(item: JSONObject) {
        val category = messageCategory(item)
        val card = cardColumn()
        card.addView(label(messageFamily(category), 10f, LIME, bold = true))
        card.addView(label(item.optString("title").ifBlank { "Message ORACXPRED" }, 21f, WHITE, bold = true).apply {
            setLineSpacing(dp(2).toFloat(), 1.05f)
        }.withMargin(top = 6))
        card.addView(label(absoluteMessageTime(item.optString("created_at")), 12f, MUTED).withMargin(top = 6))
        card.addView(View(this).apply { setBackgroundColor(LINE) },
            LinearLayout.LayoutParams(-1, dp(1)).apply { topMargin = dp(14); bottomMargin = dp(12) })
        card.addView(label(item.optString("message").ifBlank { "Ce message ne contient pas de texte." }, 15f, WHITE).apply {
            setLineSpacing(dp(3).toFloat(), 1.12f)
            setTextIsSelectable(true)
        })
        content.addView(card, fullWidth().also { it.topMargin = dp(2); it.bottomMargin = dp(12) })

        messageAction(category)?.let { (labelText, route) ->
            content.addView(actionButton(labelText) { navigateNative(route) }, fullWidth().also { it.bottomMargin = dp(8) })
        }
        content.addView(secondaryButton("Retour aux messages") { showNotifications() }, fullWidth())
    }

    private fun messageRow(item: JSONObject, onClick: () -> Unit): View {
        val category = messageCategory(item)
        val unread = !item.optBoolean("is_read", true)
        val card = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(dp(14), dp(13), dp(14), dp(13))
            background = GradientDrawable().apply {
                setColor(PANEL)
                cornerRadius = dp(16).toFloat()
                setStroke(dp(1), if (unread) LIME else LINE)
            }
            elevation = dp(1).toFloat()
            isClickable = true
            isFocusable = true
            contentDescription = (if (unread) "Non lu. " else "") + item.optString("title")
            setOnClickListener { onClick() }
            tactile(0.98f)
        }
        val iconBadge = FrameLayout(this).apply {
            background = GradientDrawable().apply {
                setColor(SOFT_PURPLE)
                cornerRadius = dp(12).toFloat()
            }
        }
        iconBadge.addView(ImageView(this).apply {
            setImageResource(messageIcon(category))
            setColorFilter(if (unread) ACCENT_DARK else MUTED)
            contentDescription = null
        }, FrameLayout.LayoutParams(dp(20), dp(20), Gravity.CENTER))
        card.addView(iconBadge, LinearLayout.LayoutParams(dp(40), dp(40)).apply {
            rightMargin = dp(12)
            topMargin = dp(1)
        })
        val body = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val head = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        head.addView(label(messageFamily(category), 10f, if (unread) LIME else MUTED, bold = true),
            LinearLayout.LayoutParams(0, -2, 1f))
        head.addView(label(relativeMessageTime(item.optString("created_at")), 10f, MUTED))
        body.addView(head, fullWidth())
        body.addView(label(item.optString("title").ifBlank { "Message ORACXPRED" },
            if (unread) 15f else 14f, WHITE, bold = unread).apply {
            maxLines = 2
            ellipsize = android.text.TextUtils.TruncateAt.END
        }.withMargin(top = 4))
        body.addView(label(item.optString("message").replace("\n", " · "), 12f, MUTED).apply {
            maxLines = 2
            ellipsize = android.text.TextUtils.TruncateAt.END
            setLineSpacing(dp(1).toFloat(), 1.08f)
        }.withMargin(top = 3))
        card.addView(body, LinearLayout.LayoutParams(0, -2, 1f))
        val dot = View(this).apply {
            background = GradientDrawable().apply {
                shape = GradientDrawable.OVAL
                setColor(LIME)
            }
            visibility = if (unread) View.VISIBLE else View.INVISIBLE
        }
        card.addView(dot, LinearLayout.LayoutParams(dp(8), dp(8)).apply {
            leftMargin = dp(8)
            topMargin = dp(7)
        })
        return card
    }

    private fun messageCategory(item: JSONObject): String {
        val category = item.optString("category").trim().lowercase()
        if (category.isNotBlank()) return category
        val type = item.optString("type").trim().lowercase()
        return when {
            type.contains("coupon") -> "coupon"
            type.contains("match") || type.contains("prediction") || type.contains("result") -> "match"
            type.contains("credit") || type.contains("account") -> "account"
            type.contains("update") || type.contains("version") -> "update"
            item.optBoolean("is_global", false) -> "announcement"
            else -> "info"
        }
    }

    private fun messageFamily(category: String): String = when (category) {
        "match" -> "MATCHS"
        "coupon" -> "COUPONS"
        "account" -> "COMPTE"
        "update" -> "MISES À JOUR"
        "announcement" -> "ANNONCES"
        else -> "INFORMATION"
    }

    private fun messageIcon(category: String): Int = when (category) {
        "match" -> R.drawable.ic_trophy
        "coupon" -> R.drawable.ic_receipt
        "account" -> R.drawable.ic_card
        "update" -> R.drawable.ic_update
        else -> R.drawable.ic_bell
    }

    private fun messageAction(category: String): Pair<String, String>? = when (category) {
        "match" -> "Ouvrir le suivi" to "tracking"
        "coupon" -> "Voir mes coupons" to "history"
        "account" -> "Voir mes crédits" to "subscription"
        "update" -> "Installer la mise à jour" to "update"
        else -> null
    }

    private fun relativeMessageTime(value: String): String {
        val epoch = parseKickoffEpoch(value)
        if (epoch <= 0) return value.replace("T", " · ").take(16)
        val seconds = System.currentTimeMillis() / 1000L - epoch
        return when {
            seconds < 60 -> "à l’instant"
            seconds < 3600 -> "il y a ${seconds / 60} min"
            seconds < 86400 -> "il y a ${seconds / 3600} h"
            seconds < 172800 -> "hier"
            seconds < 604800 -> "il y a ${seconds / 86400} j"
            else -> java.text.SimpleDateFormat("dd/MM/yy", java.util.Locale.FRANCE)
                .format(java.util.Date(epoch * 1000))
        }
    }

    private fun absoluteMessageTime(value: String): String {
        val epoch = parseKickoffEpoch(value)
        if (epoch <= 0) return "Date indisponible"
        return java.text.SimpleDateFormat("d MMMM yyyy · HH:mm", java.util.Locale.FRANCE)
            .format(java.util.Date(epoch * 1000))
    }

    private fun markMessageRead(notificationId: Int) {
        executor.execute {
            runCatching { api.post("/api/notifications/$notificationId/read", JSONObject()) }
            lastMessagesBadgeRefreshAt = 0L
            refreshMessagesBadge(force = true)
        }
    }

    private fun updateMessagesBadgeCount(unread: Int) {
        val safeCount = unread.coerceAtLeast(0)
        unreadMessagesCount = safeCount
        messagesFabBadge?.let { badge ->
            badge.text = if (safeCount > 99) "99+" else safeCount.toString()
            badge.visibility = if (safeCount > 0 && hasSession()) View.VISIBLE else View.GONE
        }
        messagesFab?.contentDescription = if (safeCount > 0) "Messages, $safeCount non lus" else "Messages"
        messagesPreviewOverlay?.let { renderMessagesPreview() }
    }

    /** Installe la couche d'aperçu au-dessus de toute l'application, comme dans la maquette HTML. */
    private fun installMessagesPreviewOverlay() {
        val overlay = FrameLayout(this).apply {
            visibility = View.GONE
            isClickable = true
            importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_YES
        }
        val scrim = View(this).apply {
            background = ColorDrawable(Color.argb(176, 2, 5, 14))
            isClickable = true
            setOnClickListener { hideMessagesPreview() }
        }
        overlay.addView(scrim, FrameLayout.LayoutParams(-1, -1))

        val sheet = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(18), dp(10), dp(18), dp(18))
            background = GradientDrawable().apply {
                setColor(PANEL)
                cornerRadii = floatArrayOf(dp(26).toFloat(), dp(26).toFloat(), dp(26).toFloat(), dp(26).toFloat(), 0f, 0f, 0f, 0f)
                setStroke(dp(1), LINE)
            }
            elevation = dp(18).toFloat()
            isClickable = true
        }
        val handle = View(this).apply {
            background = GradientDrawable().apply { setColor(MUTED); cornerRadius = dp(4).toFloat() }
            alpha = 0.62f
        }
        sheet.addView(handle, LinearLayout.LayoutParams(dp(38), dp(4)).apply { gravity = Gravity.CENTER_HORIZONTAL; bottomMargin = dp(14) })
        val heading = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        heading.addView(label("Messages", 19f, WHITE, bold = true), LinearLayout.LayoutParams(0, -2, 1f))
        val count = label("", 10f, LIME, bold = true).apply {
            setPadding(dp(10), dp(5), dp(10), dp(5))
            background = pillBackground(SOFT_PURPLE)
        }
        heading.addView(count)
        sheet.addView(heading, fullWidth().also { it.bottomMargin = dp(10) })
        val previewList = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        messagesPreviewList = previewList
        sheet.addView(previewList, fullWidth())
        val openAll = TextView(this).apply {
            text = "Ouvrir tous les messages"
            textSize = 13f
            typeface = Typeface.DEFAULT_BOLD
            gravity = Gravity.CENTER
            setTextColor(ACCENT_DARK)
            setPadding(dp(12), dp(12), dp(12), dp(12))
            background = GradientDrawable().apply { setColor(LIME); cornerRadius = dp(13).toFloat() }
            isClickable = true
            isFocusable = true
            setOnClickListener {
                hideMessagesPreview()
                showNotifications()
            }
            tactile(0.97f)
        }
        sheet.addView(openAll, fullWidth().also { it.topMargin = dp(11) })
        sheet.addView(label("Touchez à l’extérieur pour fermer", 10f, MUTED).apply { gravity = Gravity.CENTER },
            fullWidth().also { it.topMargin = dp(8) })
        messagesPreviewSheet = sheet
        overlay.addView(sheet, FrameLayout.LayoutParams(-1, -2, Gravity.BOTTOM))
        messagesPreviewOverlay = overlay
        (window.decorView as? ViewGroup)?.addView(overlay, ViewGroup.LayoutParams(-1, -1))
        renderMessagesPreview()
    }

    private fun renderMessagesPreview() {
        val host = messagesPreviewList ?: return
        host.removeAllViews()
        val sheet = messagesPreviewSheet ?: return
        val heading = (sheet.getChildAt(1) as? LinearLayout) ?: return
        (heading.getChildAt(1) as? TextView)?.text = when (unreadMessagesCount) {
            1 -> "1 non lu"
            else -> "$unreadMessagesCount non lus"
        }
        if (recentMessagePreviews.length() == 0) {
            host.addView(label("Aucun message récent à afficher.", 12f, MUTED).apply {
                gravity = Gravity.CENTER
                setPadding(dp(12), dp(17), dp(12), dp(17))
            }, fullWidth())
            return
        }
        for (index in 0 until minOf(3, recentMessagePreviews.length())) {
            val item = recentMessagePreviews.optJSONObject(index) ?: continue
            val category = messageCategory(item)
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                setPadding(dp(11), dp(10), dp(10), dp(10))
                background = GradientDrawable().apply {
                    setColor(blendColor(PANEL, WHITE, 0.035f))
                    cornerRadius = dp(14).toFloat()
                    setStroke(dp(1), LINE)
                }
                isClickable = true
                isFocusable = true
                setOnClickListener {
                    hideMessagesPreview()
                    val id = item.optInt("id", 0)
                    if (id > 0) showMessageDetail(id, item) else showNotifications()
                }
                tactile(0.98f)
            }
            val iconBadge = FrameLayout(this).apply {
                background = GradientDrawable().apply { setColor(SOFT_PURPLE); cornerRadius = dp(11).toFloat() }
            }
            iconBadge.addView(ImageView(this).apply {
                setImageResource(messageIcon(category))
                setColorFilter(LIME)
                contentDescription = null
            }, FrameLayout.LayoutParams(dp(19), dp(19), Gravity.CENTER))
            row.addView(iconBadge, LinearLayout.LayoutParams(dp(38), dp(38)).apply { rightMargin = dp(10) })
            val copy = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
            copy.addView(label(item.optString("title").ifBlank { "Message ORACXPRED" }, 12f, WHITE, bold = true).apply {
                maxLines = 1
                ellipsize = android.text.TextUtils.TruncateAt.END
            })
            copy.addView(label(item.optString("message").replace("\n", " · "), 10f, MUTED).apply {
                maxLines = 1
                ellipsize = android.text.TextUtils.TruncateAt.END
            }.withMargin(top = 2))
            row.addView(copy, LinearLayout.LayoutParams(0, -2, 1f))
            row.addView(label(relativeMessageTime(item.optString("created_at")), 9f, MUTED),
                LinearLayout.LayoutParams(-2, -2).apply { leftMargin = dp(7) })
            host.addView(row, fullWidth().also { it.bottomMargin = dp(7) })
        }
    }

    private fun showMessagesPreview() {
        val overlay = messagesPreviewOverlay ?: return showNotifications()
        if (!hasSession()) return showNotifications()
        renderMessagesPreview()
        overlay.visibility = View.VISIBLE
        overlay.alpha = 0f
        messagesPreviewSheet?.let { it.translationY = dp(360).toFloat() }
        overlay.animate().alpha(1f).setDuration(180L).start()
        messagesPreviewSheet?.animate()?.translationY(0f)?.setDuration(240L)
            ?.setInterpolator(DecelerateInterpolator(1.5f))?.start()
        if (recentMessagePreviews.length() == 0 || System.currentTimeMillis() - lastMessagesBadgeRefreshAt > 15_000L) {
            lastMessagesBadgeRefreshAt = 0L
            refreshMessagesBadge(force = true)
        }
    }

    private fun hideMessagesPreview() {
        val overlay = messagesPreviewOverlay ?: return
        messagesPreviewSheet?.animate()?.translationY(dp(360).toFloat())?.setDuration(180L)?.start()
        overlay.animate().alpha(0f).setDuration(180L).withEndAction {
            overlay.visibility = View.GONE
        }.start()
    }

    private fun notificationSettingsCard(): View {
        val enabled = NotificationHelper.notificationsEnabled(this)
        val card = cardColumn()
        card.addView(label(
            if (enabled) "Alertes système activées" else "Alertes système désactivées",
            15f,
            if (enabled) SUCCESS else DANGER,
            bold = true
        ))
        card.addView(label(
            "Coup d’envoi et résultats des matchs suivis · résultats de coupons · crédits faibles · nouvelles analyses.",
            12f,
            MUTED
        ).withMargin(top = 6))
        card.addView(label(
            if (enabled) "Les vérifications s’exécutent en arrière-plan avec WorkManager, même lorsque l’application est fermée."
            else "Autorisez les notifications pour recevoir les alertes en arrière-plan sur cet appareil.",
            11f,
            MUTED
        ).withMargin(top = 5))
        val store = NotificationStore(this)
        preferenceSwitches.clear()
        card.addView(label("ALERTES PAR CATÉGORIE", 11f, LIME, bold = true).withMargin(top = 12))
        listOf(
            "kickoffs" to "Coup d’envoi des matchs suivis",
            "match_results" to "Résultats des matchs suivis",
            "coupon_results" to "Résultats de coupons",
            "credits" to "Crédits faibles et modifications",
            "analyses" to "Nouvelles analyses automatiques",
            "announcements" to "Annonces générales"
        ).forEach { (key, labelText) ->
            val check = CheckBox(this).apply {
                text = labelText
                textSize = 13f
                setTextColor(WHITE)
                isChecked = store.pushPreference(key)
                setOnCheckedChangeListener(preferenceListener(key, store))
            }
            preferenceSwitches[key] = check
            card.addView(check, fullWidth())
        }
        card.addView(actionButton(if (enabled) "Gérer les alertes dans Android" else "Autoriser les notifications") {
            if (enabled) NotificationHelper.openNotificationSettings(this)
            else requestNotificationPermissionOrSettings()
        }, fullWidth().also { it.topMargin = dp(9) })
        card.addView(secondaryButton("Envoyer une alerte de test") {
            if (!enabled) {
                Toast.makeText(this, "Autorisez d’abord les notifications pour tester les alertes.", Toast.LENGTH_LONG).show()
                requestNotificationPermissionOrSettings()
            } else if (hasSession()) {
                // Avec FCM, le push distant remplace l’alerte locale pour ne pas
                // afficher deux notifications identiques.
                executor.execute {
                    DeviceRegistrar.register(this, api)
                    val tested = DeviceRegistrar.test(this, api)
                    val message = tested?.jsonOrNull()?.optString("message")
                        ?.takeIf { it.isNotBlank() }
                        ?: tested?.errorMessage("Test serveur indisponible.")
                    mainHandler.post {
                        if (!message.isNullOrBlank()) Toast.makeText(this, message, Toast.LENGTH_LONG).show()
                    }
                }
            } else if (NotificationHelper.showTest(this)) {
                Toast.makeText(this, "Alerte de test envoyée.", Toast.LENGTH_SHORT).show()
            }
        }, fullWidth().also { it.topMargin = dp(7) })
        return card
    }

    private fun preferenceListener(key: String, store: NotificationStore) =
        CompoundButton.OnCheckedChangeListener { _, checked ->
            store.setPushPreference(key, checked)
            if (hasSession()) {
                executor.execute {
                    runCatching { api.post("/api/push/preferences", store.pushPreferencesJson()) }
                }
            }
        }

    /** Récupère les préférences du compte et met les cases à jour sans recharger l'écran. */
    private fun syncPushPreferences(store: NotificationStore) {
        if (!hasSession()) return
        val result = runCatching { api.get("/api/push/preferences") }.getOrNull() ?: return
        val json = result.takeIf { it.ok }?.jsonOrNull() ?: return
        val preferences = json.optJSONObject("preferences") ?: return
        if (preferences.optBoolean("stored")) {
            store.applyPushPreferences(preferences)
            mainHandler.post { applyPreferenceSwitches(store) }
        } else {
            runCatching { api.post("/api/push/preferences", store.pushPreferencesJson()) }
        }
    }

    private fun applyPreferenceSwitches(store: NotificationStore) {
        preferenceSwitches.forEach { (key, box) ->
            val value = store.pushPreference(key)
            if (box.isChecked != value) {
                box.setOnCheckedChangeListener(null)
                box.isChecked = value
                box.setOnCheckedChangeListener(preferenceListener(key, store))
            }
        }
    }

    private fun maybeRequestNotificationPermission() {
        if (Build.VERSION.SDK_INT < 33) return
        if (checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED) return
        val store = NotificationStore(this)
        if (store.permissionPrompted()) return
        store.markPermissionPrompted()
        AlertDialog.Builder(this)
            .setTitle("Activer les alertes ORACXPRED")
            .setMessage("Recevez le coup d’envoi et le score final des matchs suivis, les résultats de coupons, l’alerte de crédits faibles et les nouvelles analyses, même lorsque l’application est fermée.")
            .setNegativeButton("Plus tard", null)
            .setPositiveButton("Activer") { _, _ -> requestNotificationPermissionOrSettings() }
            .show()
    }

    private fun requestNotificationPermissionOrSettings() {
        if (Build.VERSION.SDK_INT < 33) {
            NotificationHelper.openNotificationSettings(this)
            return
        }
        if (checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED) {
            NotificationHelper.openNotificationSettings(this)
            return
        }
        requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), REQUEST_NOTIFICATIONS)
    }

    private fun showContest() {
        updateNavActive("profile")
        noteScreen("contest") { showContest() }
        clearContent()
        sectionTitle("Concours des moteurs", "Classement et duels réglés à partir des résultats")
        request("Chargement du classement…", {
            val board = api.get("/api/contest/leaderboard")
            val duels = api.get("/api/contest/duels")
            val stats = api.get("/api/contest/stats")
            ApiResult(board.ok && duels.ok && stats.ok, board.status, JSONObject()
                .put("leaderboard", board.jsonOrNull()?.optJSONArray("leaderboard") ?: JSONArray())
                .put("duels", duels.jsonOrNull()?.optJSONArray("duels") ?: JSONArray())
                .put("stats", stats.jsonOrNull()?.optJSONObject("stats") ?: JSONObject()).toString())
        }) { result ->
            val json = result.jsonOrNull()
            if (!result.ok || json == null) { content.addView(messageCard("Le concours est momentanément indisponible.")); return@request }
            val stats = json.optJSONObject("stats") ?: JSONObject()
            val summary = cardColumn()
            summary.addView(label("${stats.optInt("total_picks")} prédictions · ${stats.optInt("settled_picks")} réglées · ${stats.optInt("pending_picks")} en attente", 14f, WHITE, bold = true))
            summary.addView(label("Taux de règlement ${String.format(java.util.Locale.US, "%.1f", stats.optDouble("settlement_rate"))}%", 12f, MUTED).withMargin(top = 6))
            content.addView(summary, fullWidth().also { it.bottomMargin = dp(12) })
            content.addView(label("CLASSEMENT", 12f, LIME, bold = true).withMargin(bottom = 7))
            val board = json.optJSONArray("leaderboard") ?: JSONArray()
            if (board.length() == 0) content.addView(messageCard("Le classement apparaîtra après le règlement des premières prédictions."))
            for (i in 0 until board.length()) {
                val item = board.optJSONObject(i) ?: continue
                val card = cardColumn()
                card.addView(label("${i + 1}. ${item.optString("engine_name")}", 15f, WHITE, bold = true))
                card.addView(label("${item.optInt("total_won")} gagnées / ${item.optInt("total_lost")} perdues · ${String.format(java.util.Locale.US, "%.1f", item.optDouble("overall_win_rate"))}% · ${item.optInt("total_picks")} pronostics", 12f, MUTED).withMargin(top = 6))
                if (item.optBoolean("is_top_performer")) card.addView(label(item.optString("badge_reason", "En tête"), 11f, LIME).withMargin(top = 5))
                content.addView(card, fullWidth().also { it.bottomMargin = dp(8) })
            }
            content.addView(label("DUELS RÉCENTS", 12f, LIME, bold = true).withMargin(top = 10, bottom = 7))
            val duels = json.optJSONArray("duels") ?: JSONArray()
            if (duels.length() == 0) content.addView(messageCard("Aucun duel réglé pour le moment."))
            for (i in 0 until duels.length()) {
                val duel = duels.optJSONObject(i) ?: continue
                val card = cardColumn()
                card.addView(label("${duel.optString("engine_1")} vs ${duel.optString("engine_2")}", 14f, WHITE, bold = true))
                card.addView(label("${duel.optString("engine_1_pick")} · ${duel.optString("engine_2_pick")} · Score ${duel.optString("actual_home_score")} : ${duel.optString("actual_away_score")}", 12f, MUTED).withMargin(top = 6))
                content.addView(card, fullWidth().also { it.bottomMargin = dp(8) })
            }
        }
    }

    private fun showCollectedMatches() {
        updateNavActive("profile")
        noteScreen("collected") { showCollectedMatches() }
        clearContent()
        sectionTitle("Matchs collectés", "Données importées pour l’analyse et le concours")
        request("Chargement des matchs collectés…", { api.get("/api/matchs-collectes?limit=100") }) { result ->
            val json = result.jsonOrNull()
            if (!result.ok || json == null || !json.optBoolean("success")) { content.addView(messageCard(result.errorMessage("Liste indisponible."))); return@request }
            val rows = json.optJSONArray("data") ?: JSONArray()
            content.addView(label("${rows.length()} matchs dans cette page", 12f, MUTED).withMargin(bottom = 8))
            if (rows.length() == 0) content.addView(messageCard("Aucun match collecté."))
            for (i in 0 until rows.length()) {
                val item = rows.optJSONObject(i) ?: continue
                val card = cardColumn()
                card.addView(label("${item.optString("equipe_domicile")} vs ${item.optString("equipe_exterieur")}", 14f, WHITE, bold = true))
                card.addView(label("${item.optString("jeu")} · ${item.optString("statut")} · ${item.optString("source_donnees")}", 12f, MUTED).withMargin(top = 6))
                card.addView(label("Score ${item.optString("score_domicile")} : ${item.optString("score_exterieur")}", 12f, MUTED).withMargin(top = 5))
                content.addView(card, fullWidth().also { it.bottomMargin = dp(8) })
            }
        }
    }

    private fun showAdminCollectedMatches(game: String = "all", status: String = "all") {
        clearContent()
        sectionTitle("Modération des matchs collectés", "Filtres, validation des résultats, suppression, statistiques et export")
        val gameFilter = spinner(listOf("all", "FIFA", "eFootball", "FC"), "Filtrer par jeu")
        val statusFilter = spinner(listOf("all", "en_attente", "en_cours", "termine", "annule"), "Filtrer par statut")
        gameFilter.setSelection((0 until gameFilter.count).firstOrNull { gameFilter.getItemAtPosition(it).toString() == game } ?: 0)
        statusFilter.setSelection((0 until statusFilter.count).firstOrNull { statusFilter.getItemAtPosition(it).toString() == status } ?: 0)
        val stackAdminFilters = resources.configuration.fontScale > 1.05f || resources.configuration.screenWidthDp < 380
        val filters = LinearLayout(this).apply {
            orientation = if (stackAdminFilters) LinearLayout.VERTICAL else LinearLayout.HORIZONTAL
            if (stackAdminFilters) {
                addView(gameFilter, fullWidth().also { it.bottomMargin = dp(6) })
                addView(statusFilter, fullWidth())
            } else {
                addView(gameFilter, LinearLayout.LayoutParams(0, dp(52), 1f))
                addView(statusFilter, LinearLayout.LayoutParams(0, dp(52), 1f).apply { leftMargin = dp(7) })
            }
        }
        content.addView(filters, fullWidth().also { it.bottomMargin = dp(8) })
        content.addView(secondaryButton("Appliquer les filtres") { showAdminCollectedMatches(gameFilter.selectedItem.toString(), statusFilter.selectedItem.toString()) }, fullWidth().also { it.bottomMargin = dp(7) })
        content.addView(secondaryButton("Exporter tous les matchs collectés en CSV") {
            request("Export des matchs…", { api.get("/admin/matchs-collectes/export") }) { result ->
                if (result.ok && result.body.isNotBlank()) createExport("matchs-collectes.csv", "text/csv", result.body)
                else Toast.makeText(this, result.errorMessage("Export réservé à l’administration."), Toast.LENGTH_LONG).show()
            }
        }, fullWidth().also { it.bottomMargin = dp(7) })
        content.addView(secondaryButton("Statistiques de collecte") {
            request("Chargement des statistiques…", { api.get("/admin/matchs-collectes/stats") }) { result ->
                val stats = result.jsonOrNull()?.optJSONObject("data")
                if (stats == null) Toast.makeText(this, result.errorMessage("Statistiques réservées à l’administration."), Toast.LENGTH_LONG).show()
                else AlertDialog.Builder(this).setTitle("Statistiques de collecte").setMessage("${stats.optInt("total_matches")} matchs · ${stats.optInt("last_24h")} dans les dernières 24 h\n" + (stats.optJSONObject("by_status")?.toString(2) ?: "Statuts indisponibles")).setPositiveButton("Fermer", null).show()
            }
        }, fullWidth().also { it.bottomMargin = dp(10) })
        val query = buildList {
            if (game != "all") add("jeu=${java.net.URLEncoder.encode(game, "UTF-8")}")
            if (status != "all") add("statut=${java.net.URLEncoder.encode(status, "UTF-8")}")
            add("limit=100")
        }.joinToString("&")
        request("Chargement des matchs collectés…", { api.get("/api/matchs-collectes?$query") }) { result ->
            val json = result.jsonOrNull()
            val rows = json?.optJSONArray("data")
            if (!result.ok || json?.optBoolean("success") != true || rows == null) {
                content.addView(messageCard(result.errorMessage("Liste indisponible.")), fullWidth().also { it.topMargin = dp(8) })
                return@request
            }
            content.addView(label("${json.optInt("count")} match(s) · un refus d’accès indique que le compte n’est pas administrateur.", 11f, MUTED).withMargin(bottom = 8))
            if (rows.length() == 0) content.addView(messageCard("Aucun match collecté pour ces filtres."))
            for (i in 0 until rows.length()) {
                val match = rows.optJSONObject(i) ?: continue
                val id = match.optInt("id")
                val card = cardColumn()
                card.addView(label("${match.optString("equipe_domicile")} vs ${match.optString("equipe_exterieur")}", 14f, WHITE, bold = true))
                card.addView(label("${match.optString("jeu")} · ${match.optString("statut")} · ${match.optString("source_donnees")}", 11f, MUTED).withMargin(top = 5))
                card.addView(label("${match.optString("heure_debut")} · score ${match.optString("score_domicile", "—")} : ${match.optString("score_exterieur", "—")}", 11f, MUTED).withMargin(top = 4))
                val actions = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
                actions.addView(secondaryButton("Détails") { AlertDialog.Builder(this@MainActivity).setTitle("Match collecté #$id").setMessage(match.toString(2)).setPositiveButton("Fermer", null).show() }, LinearLayout.LayoutParams(0, dp(46), 1f))
                if (match.optString("statut") == "termine") actions.addView(actionButton("Valider") {
                    AlertDialog.Builder(this@MainActivity).setTitle("Valider ce résultat ?").setMessage("Le match terminé sera marqué comme vérifié par l’administrateur.").setNegativeButton("Annuler", null).setPositiveButton("Valider") { _, _ ->
                        request("Validation…", { api.postForm("/admin/matchs-collectes/validate/$id", emptyMap()) }) { answer -> Toast.makeText(this, answer.jsonOrNull()?.optString("message") ?: answer.errorMessage("Validation refusée."), Toast.LENGTH_LONG).show(); showAdminCollectedMatches(game, status) }
                    }.show()
                }, LinearLayout.LayoutParams(0, dp(46), 1f).apply { leftMargin = dp(5) })
                actions.addView(dangerButton("Supprimer") {
                    AlertDialog.Builder(this@MainActivity).setTitle("Supprimer ce match ?").setMessage("Cette suppression est définitive.").setNegativeButton("Annuler", null).setPositiveButton("Supprimer") { _, _ ->
                        request("Suppression…", { api.delete("/admin/matchs-collectes/delete/$id") }) { answer -> Toast.makeText(this, answer.jsonOrNull()?.optString("message") ?: answer.errorMessage("Suppression refusée."), Toast.LENGTH_LONG).show(); showAdminCollectedMatches(game, status) }
                    }.show()
                }, LinearLayout.LayoutParams(0, dp(46), 1f).apply { leftMargin = dp(5) })
                card.addView(actions, fullWidth().also { it.topMargin = dp(8) })
                content.addView(card, fullWidth().also { it.bottomMargin = dp(8) })
            }
        }
    }

    private fun showAdminMenu() {
        if (!isAdminAccount) { showMore(); return }
        updateNavActive("profile")
        noteScreen("admin") { showAdminMenu() }
        clearContent()
        sectionTitle("Administration", "Outils complets du site · accès contrôlé par le serveur")
        val pages = listOf(
            "Gestion des comptes et crédits" to "/admin/users",
            "Tableau de bord serveur" to "/admin/dashboard",
            "Journal d’activité" to "/admin/activity",
            "Plans d’accès" to "/admin/plans",
            "Gestion des prédictions" to "/admin/predictions",
            "Notifications administrateur" to "/admin/notifications",
            "Sauvegardes" to "/admin/backups",
            "Modération des matchs collectés" to "/admin/matchs-collectes",
            "Vérification VERITAS (web)" to "/admin/veritas",
            "Outils ORACXPRED" to "/admin/oracx-admin",
            "Santé ORACXPRED/MASTER" to "/admin/oracxpred-health",
            "Santé moteur hybride" to "/admin/hybrid-health",
            "Tester ORACXPRED" to "/admin/test-oracxpred",
            "Tester le sélecteur de marchés" to "/admin/test-smart-selector",
            "Tester ORACXPRED/MASTER" to "/admin/test-hybrid-master",
            "Tester le moteur hybride complet" to "/admin/test-hybrid-full",
        )
        content.addView(secondaryButton("Vérification VERITAS (couverture, ROI, revues)") { showAdminVeritas() }, fullWidth().also { it.bottomMargin = dp(7) })
        content.addView(secondaryButton("Surveillance du jour (connexions, temps, prédictions)") { showAdminSurveillance() }, fullWidth().also { it.bottomMargin = dp(7) })
        pages.forEach { (title, path) -> content.addView(secondaryButton(title) {
            if (path == "/admin/users") showAdminUsersNative() else openAdminPage(path)
        }, fullWidth().also { it.bottomMargin = dp(7) }) }
        content.addView(actionButton("Créer une notification globale") { createAdminNotification() }, fullWidth().also { it.topMargin = dp(8) })
        content.addView(secondaryButton("Créer une sauvegarde") {
            request("Création de la sauvegarde…", { api.post("/admin/backup/create", JSONObject()) }) { result ->
                Toast.makeText(this, result.jsonOrNull()?.optString("backup_path") ?: result.errorMessage("Échec de la sauvegarde."), Toast.LENGTH_LONG).show()
            }
        }, fullWidth().also { it.topMargin = dp(7) })
        content.addView(dangerButton("Nettoyer les données expirées") {
            AlertDialog.Builder(this).setTitle("Confirmer le nettoyage")
                .setMessage("Le serveur va supprimer les données expirées selon sa politique de rétention.")
                .setNegativeButton("Annuler", null).setPositiveButton("Lancer") { _, _ ->
                    request("Nettoyage…", { api.post("/admin/tasks/cleanup", JSONObject()) }) { result ->
                        Toast.makeText(this, result.jsonOrNull()?.toString() ?: result.errorMessage("Nettoyage indisponible."), Toast.LENGTH_LONG).show()
                    }
                }.show()
        }, fullWidth().also { it.topMargin = dp(7) })
    }

    private fun veritasPercent(value: Double): String = String.format(java.util.Locale.US, "%.1f%%", value * 100)

    private fun veritasSignedPercent(value: Double): String = String.format(java.util.Locale.US, "%+.1f%%", value * 100)

    private fun showAdminSurveillance(day: String? = null) {
        if (!isAdminAccount) { showMore(); return }
        updateNavActive("profile")
        clearContent()
        sectionTitle("Surveillance du jour", "Connexions, temps passé, prédictions utilisées et validation · journée UTC")
        val today = java.time.LocalDate.now(java.time.ZoneOffset.UTC)
        val selected = day ?: today.toString()
        val yesterday = java.time.LocalDate.parse(selected).minusDays(1).toString()
        val dayRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        dayRow.addView(secondaryButton("Hier") { showAdminSurveillance(yesterday) }, LinearLayout.LayoutParams(0, -2, 1f).also { it.rightMargin = dp(6) })
        dayRow.addView(secondaryButton("Aujourd’hui") { showAdminSurveillance(today.toString()) }, LinearLayout.LayoutParams(0, -2, 1f).also { it.leftMargin = dp(6) })
        content.addView(dayRow, fullWidth().also { it.topMargin = dp(4); it.bottomMargin = dp(8) })
        content.addView(label("Journée du $selected", 12f, MUTED).withMargin(bottom = 8))
        request("Chargement de la surveillance…", { api.get("/api/admin/surveillance?day=$selected") }) { result ->
            val json = result.jsonOrNull()
            val report = json?.optJSONObject("report")
            val users = report?.optJSONArray("users")
            if (!result.ok || json?.optBoolean("success") != true || users == null) {
                content.addView(messageCard(result.errorMessage("Surveillance indisponible.")), fullWidth().also { it.topMargin = dp(8) })
                return@request
            }
            val totals = report.optJSONObject("totals") ?: JSONObject()
            val summary = cardColumn()
            summary.addView(label("${totals.optInt("connected")} compte(s) connecté(s) · ${totals.optInt("connections")} connexion(s) · ${totals.optInt("failed_connections")} échec(s)", 13f, WHITE, bold = true))
            summary.addView(label("${totals.optInt("predictions")} prédiction(s) utilisée(s) · ${totals.optInt("prediction_tests")} test(s) moteur", 12f, MUTED).withMargin(top = 6))
            summary.addView(label("Application ${usageDuration(totals.optInt("app_seconds"))} · Site ${usageDuration(totals.optInt("web_seconds"))} · ${totals.optInt("idle")} sans activité", 12f, MUTED).withMargin(top = 6))
            content.addView(summary, fullWidth().also { it.bottomMargin = dp(12) })

            if (users.length() == 0) {
                content.addView(messageCard("Aucun compte pour cette journée."))
                return@request
            }
            var shown = 0
            val idleNames = mutableListOf<String>()
            for (i in 0 until users.length()) {
                val user = users.optJSONObject(i) ?: continue
                val connections = user.optInt("connections")
                val predictions = user.optInt("predictions_count")
                val tests = user.optInt("prediction_tests")
                val seconds = user.optInt("total_seconds")
                if (connections == 0 && predictions == 0 && tests == 0 && seconds == 0) {
                    idleNames.add(user.optString("username"))
                    continue
                }
                shown++
                val card = cardColumn()
                val flags = buildString {
                    if (user.optBoolean("is_admin")) append(" · admin")
                    if (!user.optBoolean("is_active")) append(" · inactif")
                }
                card.addView(label(user.optString("username") + flags, 14f, WHITE, bold = true))
                card.addView(label("$connections connexion(s)" + if (user.optInt("failed_connections") > 0) " · ${user.optInt("failed_connections")} échec(s)" else "", 12f, MUTED).withMargin(top = 5))
                val appSeconds = user.optInt("app_seconds")
                val webSeconds = user.optInt("web_seconds")
                if (appSeconds > 0 || webSeconds > 0) {
                    val visits = buildString {
                        append("Temps · app ${usageDuration(appSeconds)}")
                        if (user.optInt("app_visits") > 0) append(" (${user.optInt("app_visits")} ouverture(s))")
                        append(" · site ${usageDuration(webSeconds)}")
                        if (user.optInt("web_visits") > 0) append(" (${user.optInt("web_visits")} ouverture(s))")
                    }
                    card.addView(label(visits, 12f, MUTED).withMargin(top = 4))
                }
                if (predictions > 0 || tests > 0 || user.optBoolean("trial_used")) {
                    val usage = buildString {
                        append("$predictions prédiction(s) utilisée(s)")
                        if (user.optBoolean("trial_used")) append(" · essai gratuit")
                        if (tests > 0) append(" · $tests test(s) moteur")
                    }
                    card.addView(label(usage, 12f, MUTED).withMargin(top = 4))
                }
                val matches = user.optJSONArray("matches")
                for (j in 0 until (matches?.length() ?: 0)) {
                    val match = matches?.optJSONObject(j) ?: continue
                    val validation = match.optJSONObject("validation") ?: JSONObject()
                    val score = validation.optString("score")
                    val detail = validation.optString("label") + (if (score.isNotBlank()) " $score" else "")
                    val sources = match.optJSONArray("sources_labels")?.let { array ->
                        (0 until array.length()).map { array.optString(it) }.joinToString(", ")
                    }.orEmpty()
                    card.addView(label("${match.optString("home")} – ${match.optString("away")}", 12f, WHITE, bold = true).withMargin(top = 6))
                    card.addView(label(if (sources.isBlank()) detail else "$detail · $sources", 11f, MUTED).withMargin(top = 2))
                }
                val coupons = user.optJSONArray("coupons")
                for (j in 0 until (coupons?.length() ?: 0)) {
                    val coupon = coupons?.optJSONObject(j) ?: continue
                    card.addView(label("Coupon ${coupon.optString("code")} · ${coupon.optString("status")} · ${coupon.optInt("match_count")} sélection(s)", 11f, MUTED).withMargin(top = 4))
                }
                content.addView(card, fullWidth().also { it.bottomMargin = dp(8) })
            }
            if (shown == 0) {
                content.addView(messageCard("Personne n’a utilisé la plateforme ce jour-là."))
            }
            if (idleNames.isNotEmpty()) {
                content.addView(label("SANS ACTIVITÉ (${idleNames.size})", 12f, LIME, bold = true).withMargin(top = 8, bottom = 6))
                content.addView(messageCard(idleNames.joinToString(" · ")))
            }
            content.addView(label("Le temps correspond aux signes de vie reçus (un par minute, coupure au-delà de 2 min).", 11f, MUTED).withMargin(top = 6))
        }
    }

    private fun usageDuration(seconds: Int): String = when {
        seconds <= 0 -> "—"
        seconds < 60 -> "$seconds s"
        seconds < 3600 -> "${seconds / 60} min ${seconds % 60}s"
        else -> "${seconds / 3600} h ${(seconds % 3600) / 60} min"
    }

    private fun showAdminVeritas() {
        if (!isAdminAccount) { showMore(); return }
        updateNavActive("profile")
        clearContent()
        sectionTitle("Vérification VERITAS", "Couverture, réussite, ROI et calibration des pronostics vérifiés")
        request("Chargement du rapport VERITAS…", { api.get("/api/admin/veritas/report") }) { result ->
            val json = result.jsonOrNull()
            val report = json?.optJSONObject("report")
            if (!result.ok || json?.optBoolean("success") != true || report == null) {
                content.addView(messageCard(result.errorMessage("Rapport VERITAS indisponible.")), fullWidth().also { it.topMargin = dp(12) })
                return@request
            }
            val summary = report.optJSONObject("summary") ?: JSONObject()
            val cards = cardColumn()
            cards.addView(label("${summary.optInt("decided")} / ${summary.optInt("total")} sélections tranchées · couverture ${veritasPercent(summary.optDouble("coverage"))}", 14f, WHITE, bold = true))
            cards.addView(label("Réussite ${veritasPercent(summary.optDouble("win_rate"))} · ROI ${veritasSignedPercent(summary.optDouble("roi"))} · ${summary.optDouble("profit_units")} unités", 12f, MUTED).withMargin(top = 6))
            cards.addView(label("${summary.optInt("review_required")} en revue · ${summary.optInt("unverifiable")} non vérifiables · ${report.optInt("settlements")} règlements append-only", 12f, MUTED).withMargin(top = 6))
            val calibration = report.optJSONObject("calibration")
            val brier = calibration?.optDouble("brier_score") ?: 0.0
            cards.addView(label("Brier ${String.format(java.util.Locale.US, "%.4f", brier)} · cote moyenne ${String.format(java.util.Locale.US, "%.2f", summary.optDouble("avg_odds"))}", 12f, MUTED).withMargin(top = 6))
            content.addView(cards, fullWidth().also { it.topMargin = dp(4); it.bottomMargin = dp(12) })
            val groups = listOf(
                "by_competition" to "PAR COMPÉTITION",
                "by_market" to "PAR MARCHÉ",
                "by_probability" to "PAR PROBABILITÉ",
                "by_model_version" to "PAR VERSION DE MODÈLE",
                "by_odds" to "PAR COTE",
            )
            for ((key, title) in groups) {
                val rows = report.optJSONArray(key) ?: continue
                if (rows.length() == 0) continue
                content.addView(label(title, 12f, LIME, bold = true).withMargin(top = 8, bottom = 7))
                val card = cardColumn()
                for (i in 0 until minOf(rows.length(), 12)) {
                    val row = rows.optJSONObject(i) ?: continue
                    card.addView(label("${row.optString("key")} · ${row.optInt("total")} sélections · ${veritasPercent(row.optDouble("win_rate"))} · ROI ${veritasSignedPercent(row.optDouble("roi"))}", 11f, MUTED).withMargin(top = if (i == 0) 0 else 4))
                }
                content.addView(card, fullWidth().also { it.bottomMargin = dp(7) })
            }
            loadVeritasReviews()
        }
    }

    private fun loadVeritasReviews() {
        request("Chargement des revues…", { api.get("/api/admin/veritas/reviews?status=open&limit=50") }) { result ->
            val rows = result.jsonOrNull()?.optJSONArray("reviews")
            if (!result.ok || rows == null) return@request
            content.addView(label("FILE DE REVUE", 12f, LIME, bold = true).withMargin(top = 8, bottom = 7))
            if (rows.length() == 0) {
                content.addView(messageCard("Aucune revue ouverte : tous les résultats douteux ont été tranchés."))
                return@request
            }
            for (i in 0 until rows.length()) {
                val item = rows.optJSONObject(i) ?: continue
                val card = cardColumn()
                card.addView(label("Match ${item.optString("match_id")}", 14f, WHITE, bold = true))
                card.addView(label(item.optString("reason"), 12f, MUTED).withMargin(top = 5))
                if (item.optInt("prediction_id") > 0) card.addView(label("Sélection #${item.optInt("prediction_id")}", 11f, MUTED).withMargin(top = 4))
                card.addView(secondaryButton("Résoudre la revue") { resolveVeritasReview(item.optInt("id")) }, fullWidth().also { it.topMargin = dp(7) })
                content.addView(card, fullWidth().also { it.bottomMargin = dp(8) })
            }
        }
    }

    private fun resolveVeritasReview(itemId: Int) {
        if (itemId <= 0) return
        val field = inputField().apply { hint = "Justification de la résolution"; minLines = 2 }
        AlertDialog.Builder(this).setTitle("Résoudre la revue #$itemId").setView(field)
            .setNegativeButton("Annuler", null)
            .setPositiveButton("Résoudre") { _, _ ->
                val resolution = field.text.toString().trim()
                if (resolution.isEmpty()) {
                    Toast.makeText(this, "Une justification est requise.", Toast.LENGTH_LONG).show()
                    return@setPositiveButton
                }
                request("Résolution…", { api.post("/api/admin/veritas/reviews/$itemId/resolve", JSONObject().put("resolution", resolution)) }) { result ->
                    if (!result.ok) Toast.makeText(this, result.errorMessage("Résolution impossible."), Toast.LENGTH_LONG).show()
                    showAdminVeritas()
                }
            }.show()
    }

    private fun showAdminUsersNative(keepSearch: Boolean = false) {
        if (!hasSession()) { showLogin("Connectez-vous avec un compte administrateur."); return }
        // Une action sur un compte recharge la liste sans perdre la recherche.
        if (!keepSearch) adminUsersSearch = ""
        updateNavActive("profile")
        request("Chargement des comptes…", {
            // API JSON prioritaire : plus de lecture fragile du tableau HTML.
            val apiResult = api.get("/api/admin/users?limit=100")
            val apiJson = apiResult.jsonOrNull()
            if (apiResult.ok && apiJson?.optBoolean("success") == true && apiJson.has("users")) {
                ApiResult(true, apiResult.status, apiJson.toString())
            } else api.get("/admin/dashboard")
        }) { result ->
            val json = result.jsonOrNull()
            if (result.ok && json?.optBoolean("success") == true && json.has("users")) {
                showAdminUsersJson(json.optJSONArray("users") ?: JSONArray())
            } else {
                showAdminUsersHtml(result)
            }
        }
    }

    private fun showAdminUsersJson(users: JSONArray) {
        clearContent()
        sectionTitle("Comptes et crédits", "Gestion native des utilisateurs ORACXPRED")
        content.addView(actionButton("Retour à l’administration") { showAdminMenu() }, fullWidth().also { it.bottomMargin = dp(10) })
        if (users.length() == 0) {
            content.addView(messageCard("Aucun compte à afficher."))
            return
        }

        // La liste complète reste en mémoire : le filtre ne relance aucune requête.
        val search = inputField().apply {
            hint = "Rechercher un pseudo, un e-mail ou un n° de compte"
            setSingleLine(true)
            setCompoundDrawablesWithIntrinsicBounds(R.drawable.ic_search, 0, 0, 0)
            compoundDrawablePadding = dp(10)
            setText(adminUsersSearch)
            setSelection(text.length)
        }
        content.addView(search, fullWidth().also { it.bottomMargin = dp(6) })

        val counter = label("", 12f, MUTED)
        content.addView(counter, fullWidth().also { it.bottomMargin = dp(6) })

        val listHost = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        content.addView(listHost, fullWidth())

        fun render() {
            val query = search.text.toString().trim().lowercase()
            adminUsersSearch = query
            listHost.removeAllViews()
            var shown = 0
            for (index in 0 until users.length()) {
                val user = users.optJSONObject(index) ?: continue
                if (query.isNotEmpty() && !adminUserMatches(user, query)) continue
                shown++
                addAdminUserCard(user, listHost)
            }
            val total = users.length()
            counter.text = when {
                query.isEmpty() -> if (total == 1) "1 compte" else "$total comptes"
                shown == 0 -> "Aucun compte pour « $query »"
                shown == 1 -> "1 compte sur $total"
                else -> "$shown comptes sur $total"
            }
            if (shown == 0 && query.isNotEmpty()) {
                listHost.addView(messageCard("Aucun pseudo, e-mail ou numéro ne correspond à « $query »."))
            }
        }

        search.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) = render()
            override fun afterTextChanged(s: Editable?) {}
        })
        render()
    }

    /** Un pseudo ou un e-mail contient la recherche ; un n° (#12 ou 12) doit correspondre. */
    private fun adminUserMatches(user: JSONObject, query: String): Boolean {
        if (user.optString("username").lowercase().contains(query)) return true
        if (user.optString("email").lowercase().contains(query)) return true
        val numeric = query.removePrefix("#")
        return numeric.isNotEmpty() && numeric.all { it.isDigit() } &&
            user.optInt("id", 0).toString() == numeric
    }

    private fun addAdminUserCard(user: JSONObject, host: LinearLayout) {
        val userId = user.optInt("id", 0)
        if (userId <= 0) return
        val username = user.optString("username").takeIf { it.isNotBlank() } ?: "Compte #$userId"
        val email = user.optString("email").takeIf { it.isNotBlank() && it != "null" }
        val isAdmin = user.optBoolean("is_admin")
        val isActive = user.optBoolean("is_active", true)
        val isSelf = currentUserId == userId
        val lastSeenEpoch = parseKickoffEpoch(user.optString("last_seen_at"))
        // L'activité est enregistrée au plus toutes les 2 minutes côté serveur.
        val online = lastSeenEpoch > 0 &&
            System.currentTimeMillis() / 1000L - lastSeenEpoch < 5 * 60L
        val card = cardColumn()
        card.addView(label("$username · #$userId", 16f, WHITE, bold = true))
        fun detail(labelText: String, value: String) {
            if (value.isNotBlank()) card.addView(label("$labelText : $value", 12f, MUTED).withMargin(top = 4))
        }
        detail("E-mail", email.orEmpty())
        detail("Rôle", if (isAdmin) "Administrateur" else "Utilisateur")
        detail("Statut", when {
            !isActive -> "Désactivé"
            online -> "Actif · en ligne"
            else -> "Actif"
        })
        detail("Crédits disponibles", user.optInt("credits", 0).toString())
        detail("Créé le", adminDate(user.optString("created_at")))
        detail("Dernière connexion", adminMoment(user.optString("last_login_at")))
        detail("Dernière activité", adminMoment(user.optString("last_seen_at")))
        val actions = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        actions.addView(secondaryButton("Envoyer un message") { promptAdminNotification(userId, username) }, fullWidth().also { it.topMargin = dp(4) })
        if (!isAdmin) {
            actions.addView(secondaryButton("+10 crédits") { updateAdminCredits(userId, 10) }, fullWidth().also { it.topMargin = dp(4) })
            actions.addView(secondaryButton("+20 crédits") { updateAdminCredits(userId, 20) }, fullWidth().also { it.topMargin = dp(4) })
            actions.addView(secondaryButton("Crédits personnalisés") { promptAdminCredits(userId, true) }, fullWidth().also { it.topMargin = dp(4) })
            actions.addView(dangerButton("Retirer des crédits") { promptAdminCredits(userId, false) }, fullWidth().also { it.topMargin = dp(4) })
            actions.addView(secondaryButton(if (isActive) "Désactiver le compte" else "Réactiver le compte") {
                toggleAdminActive(userId)
            }, fullWidth().also { it.topMargin = dp(4) })
            actions.addView(secondaryButton("Réinitialiser l’essai") { resetAdminTrial(userId) }, fullWidth().also { it.topMargin = dp(4) })
        }
        if (!isSelf) {
            actions.addView(secondaryButton(if (isAdmin) "Retirer le rôle admin" else "Rendre administrateur") {
                toggleAdminRole(userId)
            }, fullWidth().also { it.topMargin = dp(4) })
            if (!isAdmin) actions.addView(dangerButton("Supprimer le compte") { confirmDeleteAdminUser(userId, username) }, fullWidth().also { it.topMargin = dp(4) })
        }
        card.addView(actions, fullWidth().also { it.topMargin = dp(7) })
        host.addView(card, fullWidth().also { it.bottomMargin = dp(8) })
    }

    private fun adminToast(answer: ApiResult, success: String) {
        val message = if (answer.ok) success else answer.errorMessage("Action impossible (HTTP ${answer.status}).")
        Toast.makeText(this, message, Toast.LENGTH_SHORT).show()
    }

    private fun updateAdminCredits(userId: Int, delta: Int) {
        request("Mise à jour des crédits…", { api.post("/api/admin/users/$userId/credits", JSONObject().put("delta", delta)) }) { answer ->
            adminToast(answer, "Crédits mis à jour.")
            if (answer.ok) showAdminUsersNative(keepSearch = true)
        }
    }

    private fun promptAdminCredits(userId: Int, add: Boolean) {
        val input = inputField().apply {
            hint = if (add) "Nombre de crédits à ajouter" else "Nombre de crédits à retirer"
            inputType = android.text.InputType.TYPE_CLASS_NUMBER
            setSingleLine(true)
        }
        AlertDialog.Builder(this)
            .setTitle(if (add) "Ajouter des crédits" else "Retirer des crédits")
            .setView(input)
            .setNegativeButton("Annuler", null)
            .setPositiveButton("Valider") { _, _ ->
                val amount = input.text.toString().trim().toIntOrNull()
                if (amount == null || amount <= 0) {
                    Toast.makeText(this, "Saisissez un nombre de crédits valide.", Toast.LENGTH_SHORT).show()
                } else {
                    updateAdminCredits(userId, if (add) amount else -amount)
                }
            }.show()
    }

    private fun toggleAdminActive(userId: Int) {
        request("Mise à jour du compte…", { api.post("/api/admin/users/$userId/toggle-active", JSONObject()) }) { answer ->
            adminToast(answer, "Statut du compte mis à jour.")
            if (answer.ok) showAdminUsersNative(keepSearch = true)
        }
    }

    private fun toggleAdminRole(userId: Int) {
        request("Mise à jour du rôle…", { api.post("/api/admin/users/$userId/toggle-admin", JSONObject()) }) { answer ->
            adminToast(answer, "Rôle du compte mis à jour.")
            if (answer.ok) showAdminUsersNative(keepSearch = true)
        }
    }

    private fun resetAdminTrial(userId: Int) {
        request("Réinitialisation de l’essai…", { api.post("/api/admin/users/$userId/reset-trial", JSONObject()) }) { answer ->
            adminToast(answer, "Essai réinitialisé.")
            if (answer.ok) showAdminUsersNative(keepSearch = true)
        }
    }

    private fun confirmDeleteAdminUser(userId: Int, username: String) {
        AlertDialog.Builder(this)
            .setTitle("Supprimer le compte")
            .setMessage("Supprimer définitivement le compte « $username » ? Cette action est irréversible.")
            .setNegativeButton("Annuler", null)
            .setPositiveButton("Supprimer") { _, _ ->
                request("Suppression du compte…", { api.delete("/api/admin/users/$userId") }) { answer ->
                    adminToast(answer, "Compte supprimé définitivement.")
                    if (answer.ok) showAdminUsersNative(keepSearch = true)
                }
            }.show()
    }

    /** Date locale de l'appareil : le serveur stocke en UTC. */
    private fun adminDate(value: String): String {
        val epoch = parseKickoffEpoch(value)
        if (epoch <= 0) return "—"
        return java.text.SimpleDateFormat("dd/MM/yyyy", java.util.Locale.FRANCE)
            .format(java.util.Date(epoch * 1000))
    }

    /** « aujourd’hui à 21:12 », « hier à 08:40 »… dans l'heure de l'appareil. */
    private fun adminMoment(value: String): String {
        val epoch = parseKickoffEpoch(value)
        if (epoch <= 0) return "—"
        val date = java.util.Date(epoch * 1000)
        val day = java.text.SimpleDateFormat("dd/MM/yyyy", java.util.Locale.FRANCE)
        val hour = java.text.SimpleDateFormat("HH:mm", java.util.Locale.FRANCE)
        val today = java.text.SimpleDateFormat("dd/MM/yyyy", java.util.Locale.FRANCE)
            .format(java.util.Date())
        val yesterday = java.text.SimpleDateFormat("dd/MM/yyyy", java.util.Locale.FRANCE)
            .format(java.util.Date(System.currentTimeMillis() - 24 * 60 * 60 * 1000L))
        return when (val dayText = day.format(date)) {
            today -> "aujourd’hui à ${hour.format(date)}"
            yesterday -> "hier à ${hour.format(date)}"
            else -> "$dayText à ${hour.format(date)}"
        }
    }

    private fun showAdminUsersHtml(result: ApiResult) {
        val doc = org.jsoup.Jsoup.parse(result.body)
        val allRows = doc.select("table tbody tr")
        // Repli historique : le tableau complet est sur /admin/dashboard.
        val rows = allRows.filter { it.selectFirst("form[action*='/admin/user/']") != null }
            .ifEmpty { allRows }
        clearContent()
        sectionTitle("Comptes et crédits", "Gestion native des utilisateurs ORACXPRED")
        content.addView(actionButton("Retour à l’administration") { showAdminMenu() }, fullWidth().also { it.bottomMargin = dp(10) })
        if (!result.ok || rows.isEmpty()) {
            content.addView(messageCard(result.errorMessage("Impossible de charger les comptes. Vérifiez que le compte est administrateur.")))
            return
        }
        rows.forEach { row ->
            val cells = row.select("td")
            if (cells.isEmpty()) return@forEach
            val texts = cells.map { it.text().trim() }
            val card = cardColumn()
            if (texts.size >= 8) {
                // Tableau du dashboard : #id, avatar, pseudo, e-mail, rôle,
                // crédits, création, dernière connexion, actions.
                val accountId = texts[0].removePrefix("#").trim()
                val username = texts.getOrNull(2).orEmpty().ifBlank { "Compte #$accountId" }
                card.addView(label("$username · #$accountId", 16f, WHITE, bold = true))
                fun detail(labelText: String, value: String) {
                    if (value.isNotBlank()) card.addView(label("$labelText : $value", 12f, MUTED).withMargin(top = 4))
                }
                detail("E-mail", texts.getOrNull(3).orEmpty())
                detail("Rôle", texts.getOrNull(4).orEmpty())
                detail("Crédits disponibles", texts.getOrNull(5).orEmpty())
                detail("Créé le", texts.getOrNull(6).orEmpty())
                detail("Dernière connexion", texts.getOrNull(7).orEmpty())
                // Le serveur récent ajoute l'activité et le statut ; l'ancien
                // tableau s'arrête aux actions, on n'invente donc rien.
                if (texts.size >= 11) {
                    detail("Dernière activité", texts.getOrNull(8).orEmpty())
                    detail("Statut", texts.getOrNull(9).orEmpty())
                }
            } else {
                card.addView(label(texts.firstOrNull().orEmpty(), 16f, WHITE, bold = true))
                texts.drop(1).forEach { value ->
                    if (value.isNotBlank()) card.addView(label(value, 12f, MUTED).withMargin(top = 4))
                }
            }
            val userId = row.selectFirst("form[action*='/admin/user/']")?.attr("action")?.substringAfter("/admin/user/")?.substringBefore("/")?.toIntOrNull()
            if (userId == null) { content.addView(card, fullWidth().also { it.bottomMargin = dp(8) }); return@forEach }
            val actions = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
            row.select("form").forEach { form ->
                val action = form.attr("action")
                val hidden = LinkedHashMap<String, String>()
                form.select("input[type=hidden]").forEach { input ->
                    val name = input.attr("name").trim()
                    if (name.isNotBlank()) hidden[name] = input.attr("value")
                }
                val numeric = LinkedHashMap<String, EditText>()
                form.select("input[type=number], input[type=text]").forEach { input ->
                    val name = input.attr("name").trim()
                    if (name.isNotBlank()) {
                        val edit = inputField().apply {
                            hint = input.attr("placeholder").ifBlank { name }
                            inputType = android.text.InputType.TYPE_CLASS_NUMBER
                            setText(input.attr("value"))
                            setSingleLine(true)
                        }
                        numeric[name] = edit
                        actions.addView(edit, fullWidth().also { it.topMargin = dp(4) })
                    }
                }
                val buttons = form.select("button, input[type=submit]")
                if (buttons.isEmpty()) {
                    actions.addView(actionButton("Action") {
                        val values = LinkedHashMap(hidden)
                        numeric.forEach { (name, edit) -> values[name] = edit.text.toString() }
                        request("Mise à jour du compte…", { api.postForm(action, values) }) { answer ->
                            Toast.makeText(this, answer.jsonOrNull()?.optString("error")?.takeIf(String::isNotBlank) ?: "Action enregistrée.", Toast.LENGTH_SHORT).show()
                            showAdminUsersNative()
                        }
                    }, fullWidth().also { it.topMargin = dp(4) })
                } else {
                    buttons.forEach { button ->
                        val labelText = button.text().trim().ifBlank { button.attr("value").ifBlank { "Action" } }
                        val buttonName = button.attr("name").trim()
                        val buttonValue = button.attr("value")
                        val destructive = listOf("Désactiver", "Retirer", "Supprimer").any { labelText.contains(it, true) }
                        val submitAction: () -> Unit = {
                            val values = LinkedHashMap(hidden)
                            numeric.forEach { (name, edit) -> values[name] = edit.text.toString() }
                            if (buttonName.isNotBlank()) values[buttonName] = buttonValue
                            val submit = { request("Mise à jour du compte…", { api.postForm(action, values) }) { answer ->
                                Toast.makeText(this, answer.jsonOrNull()?.optString("error")?.takeIf(String::isNotBlank) ?: "Action enregistrée.", Toast.LENGTH_SHORT).show()
                                showAdminUsersNative()
                            } }
                            if (destructive) AlertDialog.Builder(this).setTitle("Confirmer l’action").setMessage("Cette action modifie le compte sélectionné.").setNegativeButton("Annuler", null).setPositiveButton("Confirmer") { _, _ -> submit() }.show() else submit()
                        }
                        val actionView = if (destructive) dangerButton(labelText, submitAction) else secondaryButton(labelText, submitAction)
                        actions.addView(actionView, fullWidth().also { it.topMargin = dp(4) })
                    }
                }
            }
            card.addView(actions, fullWidth().also { it.topMargin = dp(7) })
            content.addView(card, fullWidth().also { it.bottomMargin = dp(8) })
        }
    }

    private fun registerDevice() {
        if (!hasSession()) return
        DeviceRegistrar.refresh(this)
        executor.execute { runCatching { DeviceRegistrar.register(this, api) } }
    }

    /** Met à jour la pastille de solde sans attendre le réseau. */
    private fun refreshCreditBadge(balance: Int? = null) {
        val badge = creditBadge ?: return
        if (!hasSession()) {
            badge.visibility = View.GONE
            return
        }
        if (isAdminAccount) {
            badge.visibility = View.VISIBLE
            badge.text = "∞"
            badge.setTextColor(LIME)
            return
        }
        val value = balance ?: NotificationStore(this).creditBalance()
        if (value == null) {
            badge.visibility = View.GONE
            return
        }
        badge.visibility = View.VISIBLE
        badge.text = formatCount(value)
        badge.setTextColor(if (value <= LOW_CREDIT_THRESHOLD) WARN else LIME)
    }

    /** Historique des crédits : solde, alertes, débits et export CSV. */
    private fun showCredits(page: Int = 1, direction: String = "") {
        noteScreen("credits") { showCredits(page, direction) }
        updateNavActive("profile")
        if (!hasSession()) {
            showLogin("Connectez-vous pour voir votre solde et votre historique de crédits.")
            return
        }
        clearContent()
        sectionTitle("Mes crédits", "Solde, alertes et historique")
        val suffix = if (direction.isBlank()) "" else "&direction=$direction"
        request("Chargement de vos crédits…", {
            api.get("/api/account/credits?page=$page&limit=20$suffix")
        }) { result ->
            val json = result.jsonOrNull()
            if (!result.ok || json?.optBoolean("success") != true) {
                val reason = json?.optString("error")?.takeIf { it.isNotBlank() && it != "null" }
                    ?: result.errorMessage("Impossible de charger vos crédits.")
                content.addView(messageCard(reason), fullWidth())
                return@request
            }
            refreshCreditBadge(json.optInt("available", 0))
            renderCredits(json, page, direction)
        }
    }

    private fun renderCredits(json: JSONObject, page: Int, direction: String) {
        val available = json.optInt("available", 0)
        val threshold = json.optInt("low_threshold", LOW_CREDIT_THRESHOLD)
        val low = json.optBoolean("low_credit", available <= threshold)
        val exhausted = json.optBoolean("exhausted", available <= 0)

        val summary = cardColumn()
        summary.addView(label("Solde disponible", 11f, MUTED, bold = true))
        summary.addView(label(
            "$available prédiction${if (available > 1) "s" else ""}",
            30f, if (low) WARN else LIME, bold = true
        ).withMargin(top = 4))
        val totals = json.optJSONObject("totals") ?: JSONObject()
        summary.addView(label(
            "Reçues : ${totals.optInt("earned", 0)} · Consommées : ${totals.optInt("spent", 0)}",
            11f, MUTED
        ).withMargin(top = 6))
        summary.addView(label(
            if (isAdminAccount) "Compte administrateur · analyses illimitées"
            else if (trialPredictionAvailable) "Essai gratuit disponible"
            else "Essai gratuit utilisé",
            11f, if (isAdminAccount || trialPredictionAvailable) LIME else MUTED
        ).withMargin(top = 4))
        if (low) {
            summary.addView(label(
                if (exhausted) "⚠️ Solde épuisé : rechargez pour lancer une nouvelle analyse."
                else "⚠️ Il vous reste $available prédiction${if (available > 1) "s" else ""} : rechargez avant d’être bloqué.",
                12f, WARN, bold = true
            ).withMargin(top = 8))
        }
        content.addView(summary, fullWidth().also { it.bottomMargin = dp(12) })

        val filters = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        fun filterButton(text: String, value: String): View {
            val action = { if (direction != value) showCredits(1, value) }
            return if (direction == value) actionButton(text, action) else secondaryButton(text, action)
        }
        filters.addView(filterButton("Tout", ""), LinearLayout.LayoutParams(0, dp(44), 1f))
        filters.addView(filterButton("Débits", "debit"), LinearLayout.LayoutParams(0, dp(44), 1f).apply { leftMargin = dp(6) })
        filters.addView(filterButton("Crédits", "credit"), LinearLayout.LayoutParams(0, dp(44), 1f).apply { leftMargin = dp(6) })
        content.addView(filters, fullWidth().also { it.bottomMargin = dp(12) })

        val transactions = json.optJSONArray("transactions") ?: JSONArray()
        if (transactions.length() == 0) {
            content.addView(messageCard(
                if (direction.isBlank()) "Aucune opération enregistrée pour le moment."
                else "Aucune opération dans cette catégorie."
            ), fullWidth().also { it.bottomMargin = dp(12) })
        } else {
            val list = cardColumn()
            for (index in 0 until transactions.length()) {
                val row = transactions.optJSONObject(index) ?: continue
                if (list.childCount > 0) {
                    list.addView(View(this).apply { setBackgroundColor(LINE) },
                        LinearLayout.LayoutParams(-1, dp(1)).apply { topMargin = dp(9); bottomMargin = dp(9) })
                }
                list.addView(creditRow(row))
            }
            content.addView(list, fullWidth().also { it.bottomMargin = dp(12) })
        }

        val pagination = json.optJSONObject("pagination") ?: JSONObject()
        val current = pagination.optInt("page", page)
        val pages = maxOf(1, pagination.optInt("pages", 1))
        if (pages > 1) {
            val nav = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER
            }
            nav.addView(secondaryButton("Précédent") {
                if (current > 1) showCredits(current - 1, direction)
            }.apply { isEnabled = current > 1 }, LinearLayout.LayoutParams(0, dp(48), 1f))
            nav.addView(label("Page $current / $pages", 12f, MUTED).apply { gravity = Gravity.CENTER },
                LinearLayout.LayoutParams(dp(100), dp(48)))
            nav.addView(secondaryButton("Suivant") {
                if (current < pages) showCredits(current + 1, direction)
            }.apply { isEnabled = current < pages }, LinearLayout.LayoutParams(0, dp(48), 1f))
            content.addView(nav, fullWidth().also { it.bottomMargin = dp(10) })
        }

        content.addView(secondaryButton("Exporter mon historique (CSV)") {
            request("Préparation du CSV…", { api.get("/api/account/credits/export.csv") }) { export ->
                if (!export.ok || export.body.isBlank()) {
                    Toast.makeText(this, export.errorMessage("Export indisponible."), Toast.LENGTH_LONG).show()
                } else {
                    createExport("oracxpred-credits.csv", "text/csv", export.body)
                }
            }
        }, fullWidth().also { it.bottomMargin = dp(9) })
        content.addView(actionButton("Recharger mes crédits") { showOffers(origin = "profile") }, fullWidth())
    }

    private fun creditRow(row: JSONObject): View {
        val amount = row.optInt("amount", 0)
        val container = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val top = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        top.addView(label(row.optString("reason_label", "Opération"), 14f, WHITE, bold = true),
            LinearLayout.LayoutParams(0, -2, 1f))
        top.addView(label(
            if (amount > 0) "+$amount" else amount.toString(),
            15f, if (amount < 0) WARN else LIME, bold = true
        ))
        container.addView(top)
        val meta = ArrayList<String>()
        meta.add(creditDateLabel(row.optString("created_at")))
        val matchId = row.optString("match_id")
        if (matchId.isNotBlank() && matchId != "null") meta.add("match $matchId")
        meta.add("solde ${row.optInt("balance_after", 0)}")
        container.addView(label(meta.joinToString(" · "), 10f, MUTED).withMargin(top = 4))
        return container
    }

    private fun creditDateLabel(raw: String): String {
        if (raw.isBlank() || raw == "null" || raw.length < 10) return "—"
        val date = raw.take(10)
        val time = if (raw.length >= 16) raw.substring(11, 16) else ""
        return runCatching {
            "${date.substring(8, 10)}/${date.substring(5, 7)}/${date.take(4)}" +
                if (time.isNotBlank()) " $time" else ""
        }.getOrDefault(date)
    }

    private fun refreshAccountRole(after: (() -> Unit)? = null) {
        if (!hasSession()) { isAdminAccount = false; trialPredictionAvailable = false; applyAuthNavigation(); after?.invoke(); return }
        accountExecutor.execute {
            // L’API JSON donne le rôle et le nom sans analyser le HTML.
            val apiResult = profileSnapshot()
            val profile = apiResult?.takeIf { it.ok }?.jsonOrNull()?.optJSONObject("profile")
            val summary = accountSummary()?.takeIf { it.ok }?.jsonOrNull()
            val admin = if (profile != null) {
                profile.optBoolean("is_admin")
            } else {
                val result = runCatching { api.get("/profile") }.getOrNull()
                result?.ok == true && runCatching {
                    val document = org.jsoup.Jsoup.parse(result.body)
                    // Repli pour les versions du serveur sans API JSON.
                    document.selectFirst(".profile-role") != null ||
                        document.select("span.role").any { it.text().contains("Administrateur", ignoreCase = true) } ||
                        document.select(".stat").any { stat ->
                            stat.selectFirst("strong")?.text()?.trim().equals("Admin", ignoreCase = true)
                        }
                }.getOrDefault(false)
            }
            val username = profile?.optString("username")?.takeIf { it.isNotBlank() }
            val trialAvailable = summary?.optJSONObject("credits")?.optBoolean("trial_available")
            val creditsAvailable = summary?.optJSONObject("credits")?.optInt("available", -1)
            val userId = profile?.optInt("id", 0)?.takeIf { it > 0 }
            val expired = apiResult?.status == 401
            mainHandler.post {
                if (expired) {
                    expireSession()
                    after?.invoke()
                    return@post
                }
                isAdminAccount = admin
                if (trialAvailable != null) trialPredictionAvailable = trialAvailable && !admin
                if (userId != null) currentUserId = userId
                // Une session restaurée sans nouvelle connexion garde elle
                // aussi sa progression de tutoriel propre au compte.
                if (username != null) rememberTutorialAccount(username)
                if (admin) statusText.text = "Admin"
                else if (username != null) statusText.text = username
                refreshCreditBadge(creditsAvailable?.takeIf { it >= 0 })
                applyAuthNavigation()
                after?.invoke()
            }
        }
    }

    private fun openAdminPage(path: String) {
        if (!hasSession()) { showLogin("Connectez-vous avec un compte administrateur."); return }
        request("Vérification des droits…", {
            // Vérification JSON prioritaire, avec repli sur le tableau HTML.
            val apiResult = api.get("/api/admin/overview")
            if (apiResult.ok && apiResult.jsonOrNull()?.optBoolean("success") == true) apiResult
            else api.get("/admin/dashboard")
        }) { result ->
            val apiOk = result.ok && result.jsonOrNull()?.optBoolean("success") == true
            val htmlOk = result.ok && !result.body.contains("Connexion administrateur", true) &&
                !(result.body.contains("Se connecter", true) && !result.body.contains("admin-status", true))
            if (!apiOk && !htmlOk) {
                isAdminAccount = false
                Toast.makeText(this, "Cette fonction nécessite un compte administrateur.", Toast.LENGTH_LONG).show()
                showMore()
                return@request
            }
            isAdminAccount = true
            statusText.text = "Admin"
            loadNativePortal(path, "Espace administrateur")
        }
    }

    private fun showAdminWebPage(path: String) {
        showSiteWebPage(path, "Espace administrateur", true)
    }

    private fun showSiteWebPage(path: String, pageTitle: String, admin: Boolean = false) {
        noteScreen("web:$path") { showSiteWebPage(path, pageTitle, admin) }
        clearContent()
        sectionTitle(pageTitle, "Page ORACXPRED complète et interactive")
        if (admin) content.addView(actionButton("Retour à tous les outils administrateur") { showAdminMenu() }, fullWidth().also { it.bottomMargin = dp(8) })
        adminWebView?.destroy()
        val web = WebView(this)
        adminWebView = web
        web.settings.javaScriptEnabled = true
        web.settings.domStorageEnabled = true
        web.settings.loadWithOverviewMode = true
        web.settings.useWideViewPort = true
        web.settings.builtInZoomControls = true
        web.settings.displayZoomControls = false
        web.settings.javaScriptCanOpenWindowsAutomatically = false
        web.webChromeClient = object : WebChromeClient() {
            override fun onShowFileChooser(webView: AndroidWebView, filePathCallback: ValueCallback<Array<Uri>>, params: WebChromeClient.FileChooserParams): Boolean {
                pendingWebFileCallback?.onReceiveValue(null)
                pendingWebFileCallback = filePathCallback
                val accept = params.acceptTypes.filter(String::isNotBlank).firstOrNull() ?: "*/*"
                val picker = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
                    addCategory(Intent.CATEGORY_OPENABLE)
                    type = accept
                    putExtra(Intent.EXTRA_ALLOW_MULTIPLE, params.mode == FileChooserParams.MODE_OPEN_MULTIPLE)
                }
                return runCatching { startActivityForResult(picker, REQUEST_WEB_FILE_PICKER); true }
                    .getOrElse { pendingWebFileCallback = null; filePathCallback.onReceiveValue(null); false }
            }
        }
        web.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, request: android.webkit.WebResourceRequest): Boolean {
                val target = request.url
                if (target.host == Uri.parse(SERVER_ORIGIN).host) return false
                if (target.scheme == "https" || target.scheme == "mailto" || target.scheme == "tel") {
                    runCatching { startActivity(Intent(Intent.ACTION_VIEW, target)) }
                    return true
                }
                return true
            }

            override fun onPageFinished(view: WebView, url: String) {
                if (admin && (url.contains("/admin/login") || url.endsWith("/login"))) {
                    Toast.makeText(this@MainActivity, "Reconnectez-vous avec le compte administrateur.", Toast.LENGTH_LONG).show()
                }
                view.evaluateJavascript("(function(){var s=document.createElement('style');s.textContent='.app-mobile-nav{display:none!important} body{padding-bottom:16px!important}';document.head.appendChild(s)})()", null)
                val route = Uri.parse(url).path.orEmpty()
                when (route) {
                    "/" -> updateNavActive("home")
                    "/coupon" -> updateNavActive("coupon")
                    "/suivi" -> updateNavActive("tracking")
                    "/notifications", "/notifications/center" -> updateNavActive("profile")
                    "/subscription" -> updateNavActive("profile")
                    "/profile" -> updateNavActive("profile")
                }
                WebCookieManager.getInstance().flush()
            }
        }
        web.setDownloadListener { url, userAgent, contentDisposition, mimeType, _ ->
            runCatching {
                val download = android.app.DownloadManager.Request(Uri.parse(url)).apply {
                    setMimeType(mimeType)
                    setTitle(android.webkit.URLUtil.guessFileName(url, contentDisposition, mimeType))
                    setDescription("Téléchargement depuis ORACXPRED")
                    setNotificationVisibility(android.app.DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
                    addRequestHeader("User-Agent", userAgent ?: "ORACXPRED-Android/1.2")
                    WebCookieManager.getInstance().getCookie(url)?.let { addRequestHeader("Cookie", it) }
                }
                (getSystemService(Context.DOWNLOAD_SERVICE) as android.app.DownloadManager).enqueue(download)
                Toast.makeText(this, "Téléchargement lancé dans le dossier Téléchargements.", Toast.LENGTH_SHORT).show()
            }.onFailure { Toast.makeText(this, "Impossible de télécharger ce fichier.", Toast.LENGTH_LONG).show() }
        }
        val cookieJar = WebCookieManager.getInstance()
        cookieJar.setAcceptCookie(true)
        web.contentDescription = "Page $pageTitle"
        val landscape = resources.configuration.orientation == Configuration.ORIENTATION_LANDSCAPE
        val minimumWebHeight = if (landscape) dp(260) else dp(420)
        val webHeight = (resources.displayMetrics.heightPixels - headerHeightPx - navHeightPx - dp(70))
            .coerceAtLeast(minimumWebHeight)
        content.addView(web, fullWidth().apply { height = webHeight })
        val sessionCookies = cookies.cookieStore.getCookies().toList()
        if (sessionCookies.isEmpty()) web.loadUrl(SERVER_ORIGIN + path)
        else {
            val remaining = java.util.concurrent.atomic.AtomicInteger(sessionCookies.size)
            sessionCookies.forEach { cookie ->
                // HttpCookie.isHttpOnly() n’existe qu’à partir d’Android 7.0.
                val httpOnly = if (Build.VERSION.SDK_INT >= 24 && cookie.isHttpOnly) "; HttpOnly" else ""
                cookieJar.setCookie(SERVER_ORIGIN, "${cookie.name}=${cookie.value}; Path=/; Secure; SameSite=Lax$httpOnly") {
                    if (remaining.decrementAndGet() == 0) {
                        cookieJar.flush()
                        web.loadUrl(SERVER_ORIGIN + path)
                    }
                }
            }
        }
    }

    private fun createAdminNotification() {
        composeAdminNotification(targetUserId = null, targetName = null)
    }

    private fun promptAdminNotification(userId: Int, username: String) {
        composeAdminNotification(targetUserId = userId, targetName = username)
    }

    /** Un même formulaire envoie soit à tous les comptes, soit à un seul. */
    private fun composeAdminNotification(targetUserId: Int?, targetName: String?) {
        val title = inputField().apply { hint = "Titre" }
        val message = inputField().apply { hint = "Message"; minLines = 3 }
        val fields = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(20), 0, dp(20), 0); addView(title); addView(message) }
        val toOneAccount = targetUserId != null
        AlertDialog.Builder(this)
            .setTitle(if (toOneAccount) "Message à $targetName" else "Notification globale")
            .setMessage(if (toOneAccount) "Ce message n’arrive que sur ce compte."
            else "Cette annonce n’arrive que sur les comptes déjà inscrits.")
            .setView(fields)
            .setNegativeButton("Annuler", null).setPositiveButton("Envoyer", null).create().also { dialog ->
                dialog.setOnShowListener {
                    dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                        if (title.text.isBlank() || message.text.isBlank()) { title.error = "Titre requis"; return@setOnClickListener }
                        val body = JSONObject().put("title", title.text.toString()).put("message", message.text.toString())
                            .put("priority", "normal").put("type", "info").put("display_duration", 5000)
                            .put("is_global", !toOneAccount)
                        if (targetUserId != null) body.put("user_id", targetUserId)
                        request("Envoi de la notification…", { api.post("/admin/notification/create", body) }) { result ->
                            Toast.makeText(this, if (result.ok) {
                                if (toOneAccount) "Message envoyé à $targetName." else "Annonce globale envoyée."
                            } else {
                                result.errorMessage("Envoi refusé ou accès administrateur requis.")
                            }, Toast.LENGTH_LONG).show()
                            if (result.ok) dialog.dismiss()
                        }
                    }
                }
                dialog.show()
            }
    }

    private fun logout() {
        request("Déconnexion…", {
            // Retire l’appareil du compte avant d’effacer la session.
            runCatching { api.delete("/api/devices/${DeviceRegistrar.token(this)}") }
            api.get("/logout")
        }) {
            clearLocalSession()
            showLogin("Vous êtes déconnecté.")
        }
    }

    /** Efface la session locale et remet l’interface dans son état invité. */
    private fun clearLocalSession() {
        NotificationScheduler.onLogout(this)
        cookies.cookieStore.removeAll()
        WebCookieManager.getInstance().removeAllCookies(null)
        WebCookieManager.getInstance().flush()
        getSharedPreferences("secure_login", MODE_PRIVATE).edit().remove("cookies").apply()
        statusText.text = "Connexion requise"
        isAdminAccount = false
        trialPredictionAvailable = false
        currentUserId = null
        profileAvatarUrl = null
        profileDisplayName = ""
        // La prochaine connexion choisira elle-même son état de tutoriel.
        tutorialPrefs().edit().remove(TUTORIAL_ACCOUNT_KEY).apply()
        // Les caches de compte ne doivent jamais survivre à la session.
        invalidateSessionCaches()
        // L’analyse en mémoire appartient au compte précédent : on la retire.
        analysisZone = null
        analysisFallback = ""
        analysisMatchId = null
        analysisMatch = null
        predictionImageData = null
        predictionImageMatchId = null
        // L’aperçu et le compteur de messages aussi : sans cela, une connexion
        // rapprochée affichait les messages du compte précédent.
        messagesSessionGeneration++
        recentMessagePreviews = JSONArray()
        unreadMessagesCount = 0
        lastMessagesBadgeRefreshAt = 0L
        messagesFabBadge?.apply { text = ""; visibility = View.GONE }
        messagesFab?.contentDescription = "Messages"
        hideMessagesPreview()
        renderMessagesPreview()
        applyAuthNavigation()
    }

    /** Session refusée par le serveur : on repasse immédiatement en mode invité. */
    private fun expireSession() {
        if (!hasSession()) return
        clearLocalSession()
        Toast.makeText(this, "Votre session a expiré. Reconnectez-vous.", Toast.LENGTH_LONG).show()
    }

    private fun showAssistant(initialPrompt: String? = null) {
        if (!hasSession()) { showLogin("Connectez-vous pour utiliser l’assistant."); return }
        updateNavActive("profile")
        noteScreen("assistant") { showAssistant(initialPrompt) }
        clearContent()
        sectionTitle("Assistant ORACXPRED", "Questions sur les matchs, les cotes et les fonctions du compte")
        content.addView(label("Analyse indicative uniquement. Aucune réponse ne garantit un résultat.", 12f, MUTED).withMargin(bottom = 10))
        val transcript = cardColumn()
        for (i in 0 until assistantMessages.length()) {
            val item = assistantMessages.optJSONObject(i) ?: continue
            val fromUser = item.optString("role") == "user"
            addAssistantBubble(transcript, fromUser, item.optString("content"))
        }
        if (assistantMessages.length() == 0) addAssistantBubble(transcript, false, "Bonjour. Je peux vous aider à comprendre les matchs, les cotes et les fonctionnalités de votre compte.")
        content.addView(transcript, fullWidth().also { it.bottomMargin = dp(10) })
        val input = inputField().apply {
            hint = "Écrivez votre message…"
            minLines = 2
            maxLines = 5
        }
        content.addView(input, fullWidth().also { it.bottomMargin = dp(8) })
        lateinit var sendButton: Button
        sendButton = actionButton("Envoyer à l’assistant") {
            val message = (initialPrompt ?: input.text.toString()).trim()
            if (message.isBlank()) { input.error = "Écrivez un message"; return@actionButton }
            assistantMessages.put(JSONObject().put("role", "user").put("content", message))
            input.setText("")
            input.hint = "Votre message a été envoyé…"
            sendButton.isEnabled = false
            sendButton.text = "L’assistant prépare sa réponse…"
            addAssistantBubble(transcript, true, message)
            val pending = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL; setPadding(dp(12), dp(10), dp(12), dp(10)); background = softBox(12) }
            pending.addView(ProgressBar(this).apply {
                isIndeterminate = true
                contentDescription = "Chargement de la réponse de l’assistant"
            }, LinearLayout.LayoutParams(dp(18), dp(18)))
            pending.addView(label("  L’assistant rédige sa réponse…", 12f, MUTED), LinearLayout.LayoutParams(0, -2, 1f))
            pending.tag = "assistant-pending"
            transcript.addView(pending, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(9) })
            transcript.post { (content.parent as? ScrollView)?.fullScroll(View.FOCUS_DOWN) }
            val window = JSONArray()
            val start = maxOf(0, assistantMessages.length() - 12)
            for (i in start until assistantMessages.length()) window.put(assistantMessages.optJSONObject(i))
            request("L’assistant prépare sa réponse…", {
                api.post("/api/assistant/chat", JSONObject().put("messages", window).put("page", "/"))
            }) { result ->
                val json = result.jsonOrNull()
                if (!result.ok || json == null) {
                    assistantMessages.put(JSONObject().put("role", "assistant").put("content", result.errorMessage("Assistant indisponible.")))
                    showAssistant()
                    return@request
                }
                assistantMessages.put(JSONObject().put("role", "assistant").put("content", json.optString("reply")))
                val action = json.optJSONObject("action")
                if (action?.optString("type") == "navigate") {
                    val path = action.optString("path")
                    assistantMessages.put(JSONObject().put("role", "assistant").put("content", "J’ouvre la page demandée."))
                    navigateNative(path)
                } else if (action?.optString("type") == "confirm") {
                    showAssistant()
                    AlertDialog.Builder(this)
                        .setTitle("Confirmer l’action administrateur")
                        .setMessage(action.optString("label", "Confirmer cette modification ?"))
                        .setNegativeButton("Annuler", null)
                        .setPositiveButton("Confirmer") { _, _ ->
                            request("Exécution de l’action…", { api.post("/api/assistant/confirm", JSONObject().put("id", action.optString("id")).put("confirm", true)) }) { confirmation ->
                                assistantMessages.put(JSONObject().put("role", "assistant").put("content", confirmation.jsonOrNull()?.optString("message") ?: confirmation.errorMessage("Action refusée.")))
                                showAssistant()
                            }
                        }.show()
                } else showAssistant()
            }
            if (initialPrompt != null) input.setText("")
        }
        content.addView(sendButton, fullWidth())
        content.addView(secondaryButton("Effacer la conversation") { assistantMessages = JSONArray(); showAssistant() }, fullWidth().also { it.topMargin = dp(7) })
        if (initialPrompt != null) input.setText(initialPrompt)
    }

    private fun addAssistantBubble(parent: LinearLayout, fromUser: Boolean, text: String) {
        val bubble = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(12), dp(9), dp(12), dp(9))
            background = GradientDrawable().apply {
                setColor(if (fromUser) palette.ownBubble else PANEL)
                cornerRadius = dp(14).toFloat()
                setStroke(dp(1), if (fromUser) palette.ownBubbleBorder else LINE)
            }
        }
        bubble.addView(label(if (fromUser) "VOUS" else "ORACXPRED · ASSISTANT", 9f, if (fromUser) ACCENT_DARK else LIME, bold = true))
        bubble.addView(label(text, 13f, WHITE).apply { setLineSpacing(dp(2).toFloat(), 1.05f) }.withMargin(top = 4))
        val row = LinearLayout(this).apply { gravity = if (fromUser) Gravity.RIGHT else Gravity.LEFT }
        row.addView(bubble, LinearLayout.LayoutParams(-2, -2).apply { width = (resources.displayMetrics.widthPixels * .82f).toInt() })
        parent.addView(row, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(8) })
    }

    /** Écrans qui remplacent tout le contenu : ils s'ouvrent en fondu. */
    private val animatedNativePaths = setOf(
        "/", "home", "/coupon", "coupon", "/analysis", "analysis", "/suivi", "tracking",
        "/contest", "/profile", "profile", "/subscription", "subscription",
        "history", "/history", "notifications", "/notifications", "/notifications/center"
    )

    private fun navigateNative(path: String) {
        if (path.startsWith("https://", ignoreCase = true)) {
            openExternalLink(path)
            return
        }
        if (path in animatedNativePaths) beginScreenTransition()
        messageDetailOpen = false
        when {
            path == "oracle" || (path == "/" && hubUi) -> showOracle()
            path == "/" || path == "home" -> showMatches(true)
            path == "/coupon" || path == "coupon" -> showCouponForm()
            path == "/analysis" || path == "analysis" -> showAnalysisHub()
            path == "/suivi" || path == "tracking" -> showTracking()
            path == "/contest" -> showContest()
            path == "/profile" || path == "profile" -> showMore()
            path == "/subscription" || path == "subscription" -> showOffers(origin = "profile")
            path == "history" || path == "/history" -> showHistory()
            path == "notifications" || path == "/notifications" || path == "/notifications/center" -> showNotifications()
            path == "update" || path == "/update" -> {
                forceUpdatePrompt = true
                checkForAppUpdate(force = true)
            }
            path.startsWith("/admin/") -> openAdminPage(path)
            else -> openPortal(path)
        }
    }

    private fun openPortal(path: String) {
        val safePath = path.takeIf { it.startsWith("/") && !it.startsWith("//") } ?: "/"
        updateNavActive(when (safePath) { "/profile", "/subscription" -> "profile"; else -> currentRoute })
        loadNativePortal(safePath, "ORACXPRED")
    }

    private fun loadNativePortal(path: String, title: String) {
        noteScreen("portal:$path") { loadNativePortal(path, title) }
        val generation = contentGeneration
        request("Chargement de la page…", {
            if (path == "/profile") {
                val profileResult = profileSnapshot()
                val profile = profileResult?.jsonOrNull()?.optJSONObject("profile")
                if (profileResult?.ok == true && profile != null) {
                    profileAvatarUrl = profile.optString("avatar_url").takeIf { it.isNotBlank() && it != "null" }
                    profileDisplayName = profile.optString("username").ifBlank { profileDisplayName }
                }
            }
            api.get(path)
        }) { result ->
            if (generation != contentGeneration) return@request
            if (!result.ok) {
                content.addView(messageCard(result.errorMessage("Cette page est momentanément indisponible.")))
                return@request
            }
            val page = PortalPageParser.parse(result.body, path)
            clearContent()
            sectionTitle(title, page.summary.ifBlank { "Fonctions ORACXPRED disponibles dans l’application" })
            renderPortalPage(path, page)
        }
    }

    private fun renderPortalPage(path: String, page: PortalPage) {
        clearContent()
        sectionTitle(page.title, page.summary.ifBlank { "Fonctions du serveur ORACXPRED" })
        if (path == "/profile") content.addView(profileHeaderCard(), fullWidth().also { it.bottomMargin = dp(10) })
        if (path.startsWith("/admin/") && page.title.contains("connexion", true)) {
            content.addView(actionButton("Se connecter") { showLogin("Connectez-vous avec un compte administrateur.") }, fullWidth())
            return
        }
        page.sections.forEach { content.addView(label(it, 13f, LIME, bold = true).withMargin(top = 5, bottom = 5)) }
        if (path == "/profile") {
            content.addView(actionButton("Changer la photo de profil") { pickProfilePhoto(returnToPortal = true) }, fullWidth().also { it.bottomMargin = dp(8) })
        }
        page.rows.forEach { values ->
            val card = cardColumn()
            values.take(8).forEachIndexed { index, value -> card.addView(label(if (index == 0) value else "• $value", if (index == 0) 13f else 11f, if (index == 0) WHITE else MUTED, bold = index == 0).withMargin(bottom = 4)) }
            content.addView(card, fullWidth().also { it.bottomMargin = dp(7) })
        }
        page.links.forEach { link ->
            content.addView(actionButton(link.label) { navigateNative(link.path) }, fullWidth().also { it.bottomMargin = dp(6) })
        }
        page.forms.forEach { form -> renderPortalForm(path, form) }
        if (page.rows.isEmpty() && page.forms.isEmpty() && page.links.isEmpty() && page.summary.isBlank()) {
            content.addView(messageCard("Aucun contenu disponible sur cette page."))
        }
    }

    private fun renderPortalForm(currentPath: String, form: PortalForm) {
        val box = cardColumn()
        val controls = LinkedHashMap<String, View>()
        form.fields.filter { it.type != "hidden" && it.type != "file" }.forEach { field ->
            box.addView(fieldLabel(field.label))
            when (field.type) {
                "select" -> {
                    val values = field.options.map { it.second }
                    val widget = spinner(values.ifEmpty { listOf(field.value) }, field.label)
                    val selected = field.options.indexOfFirst { it.first == field.value }
                    if (selected >= 0) widget.setSelection(selected)
                    controls[field.name] = widget
                    box.addView(widget, fullWidth())
                }
                "checkbox", "radio" -> {
                    val widget = CheckBox(this).apply { text = field.label; isChecked = field.checked; setTextColor(WHITE) }
                    controls[field.name] = widget
                    box.addView(widget, fullWidth())
                }
                else -> {
                    val widget = inputField().apply {
                        hint = field.label
                        setText(field.value)
                        inputType = when (field.type) {
                            "number" -> android.text.InputType.TYPE_CLASS_NUMBER or android.text.InputType.TYPE_NUMBER_FLAG_DECIMAL
                            "email" -> android.text.InputType.TYPE_CLASS_TEXT or android.text.InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS
                            "password" -> android.text.InputType.TYPE_CLASS_TEXT or android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD
                            else -> android.text.InputType.TYPE_CLASS_TEXT
                        }
                    }
                    controls[field.name] = widget
                    box.addView(widget, fullWidth())
                }
            }
        }
        val safeAction = when {
            form.action.startsWith("/") && !form.action.startsWith("//") -> form.action
            else -> currentPath
        }
        form.buttons.take(8).forEach { button ->
            box.addView(actionButton(button.label) {
                val values = LinkedHashMap<String, String>()
                form.fields.filter { it.type == "hidden" }.forEach { values[it.name] = it.value }
                controls.forEach { (name, view) ->
                    values[name] = when (view) {
                        is EditText -> view.text.toString()
                        is Spinner -> form.fields.firstOrNull { it.name == name }?.options?.getOrNull(view.selectedItemPosition)?.first.orEmpty()
                        is CheckBox -> if (view.isChecked) "on" else ""
                        else -> ""
                    }
                }
                if (button.name.isNotBlank()) values[button.name] = button.value
                val confirmNeeded = button.label.contains("supprimer", true) || button.label.contains("retirer", true) || button.label.contains("désactiver", true)
                val submit = {
                    request("Enregistrement…", {
                        when (form.method) {
                            "DELETE" -> api.delete(safeAction)
                            "GET" -> api.get(safeAction + "?" + values.entries.joinToString("&") { "${java.net.URLEncoder.encode(it.key, "UTF-8")}=${java.net.URLEncoder.encode(it.value, "UTF-8")}" })
                            else -> api.postForm(safeAction, values)
                        }
                    }) { result ->
                        val json = result.jsonOrNull()
                        val message = json?.optString("error")?.takeIf(String::isNotBlank)
                        if (!result.ok || (json?.has("success") == true && !json.optBoolean("success"))) {
                            Toast.makeText(this, message ?: result.errorMessage("Action refusée par le serveur."), Toast.LENGTH_LONG).show()
                        } else Toast.makeText(this, json?.optString("message")?.takeIf(String::isNotBlank) ?: "Action enregistrée.", Toast.LENGTH_SHORT).show()
                        if (result.ok) invalidateSessionCaches()
                        openPortal(currentPath)
                    }
                }
                if (confirmNeeded) AlertDialog.Builder(this).setTitle("Confirmer l’action")
                    .setMessage("Cette action va modifier les données du compte ou du serveur.")
                    .setNegativeButton("Annuler", null).setPositiveButton("Confirmer") { _, _ -> submit() }.show()
                else submit()
            }, fullWidth().also { it.topMargin = dp(6) })
        }
        content.addView(box, fullWidth().also { it.bottomMargin = dp(9) })
    }

    private fun createExport(filename: String, mime: String, contentText: String) {
        pendingExport = filename to contentText
        val intent = Intent(Intent.ACTION_CREATE_DOCUMENT).apply {
            addCategory(Intent.CATEGORY_OPENABLE)
            type = mime
            putExtra(Intent.EXTRA_TITLE, filename)
        }
        @Suppress("DEPRECATION")
        startActivityForResult(intent, REQUEST_EXPORT)
    }

    @Deprecated("Required to receive the Android document picker result")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == REQUEST_INSTALL_UPDATE) {
            val info = pendingUpdate
            pendingUpdate = null
            if (info == null) return
            val allowed = Build.VERSION.SDK_INT < Build.VERSION_CODES.O || packageManager.canRequestPackageInstalls()
            if (allowed) downloadUpdateApk(info)
            else Toast.makeText(this, "Autorisation refusée · la mise à jour passera par le site.", Toast.LENGTH_LONG).show()
            return
        }
        if (requestCode == REQUEST_WEB_FILE_PICKER) {
            val results = if (resultCode != RESULT_OK) null else WebChromeClient.FileChooserParams.parseResult(resultCode, data)
            pendingWebFileCallback?.onReceiveValue(results)
            pendingWebFileCallback = null
            return
        }
        if (requestCode == REQUEST_PROFILE_IMAGE && resultCode == RESULT_OK && data?.data != null) {
            uploadProfilePhoto(data.data!!)
            return
        }
        if (requestCode == REQUEST_PDF_EXPORT && resultCode == RESULT_OK && data?.data != null) {
            val pdf = pendingPdfExport ?: return
            runCatching { contentResolver.openOutputStream(data.data!!)?.use { it.write(pdf.second) } }
                .onSuccess { Toast.makeText(this, "${pdf.first} enregistré.", Toast.LENGTH_LONG).show() }
                .onFailure { Toast.makeText(this, "Impossible d’enregistrer le PDF.", Toast.LENGTH_LONG).show() }
            pendingPdfExport = null
            return
        }
        if (requestCode != REQUEST_EXPORT || resultCode != RESULT_OK || data?.data == null) return
        val export = pendingExport ?: return
        runCatching { contentResolver.openOutputStream(data.data!!)?.use { it.write(export.second.toByteArray(Charsets.UTF_8)) } }
            .onSuccess { Toast.makeText(this, "${export.first} enregistré.", Toast.LENGTH_LONG).show() }
            .onFailure { Toast.makeText(this, "Impossible d’enregistrer le fichier.", Toast.LENGTH_LONG).show() }
        pendingExport = null
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        val granted = grantResults.isNotEmpty() && grantResults[0] == PackageManager.PERMISSION_GRANTED
        if (requestCode == REQUEST_SAVE_GALLERY) {
            val target = pendingGallerySave
            pendingGallerySave = null
            if (granted && target != null) saveImageToPhoneGallery(target)
            else Toast.makeText(this, "Autorisez l’accès au stockage pour enregistrer l’image dans la galerie.", Toast.LENGTH_LONG).show()
            return
        }
        if (requestCode != REQUEST_NOTIFICATIONS) return
        if (granted) {
            NotificationScheduler.scheduleImmediate(this)
            Toast.makeText(this, "Alertes activées. Les vérifications se feront en arrière-plan.", Toast.LENGTH_SHORT).show()
        } else {
            Toast.makeText(this, "Notifications désactivées. Vous pouvez les autoriser dans les réglages Android.", Toast.LENGTH_LONG).show()
            if (Build.VERSION.SDK_INT >= 33 &&
                !shouldShowRequestPermissionRationale(Manifest.permission.POST_NOTIFICATIONS)) {
                NotificationHelper.openNotificationSettings(this)
            }
        }
    }

    private fun showLogin(message: String? = null) {
        noteScreen("login") { showLogin(message) }
        clearContent()
        sectionTitle("Connexion", "Connectez-vous à votre compte ORACXPRED")
        if (message != null) content.addView(messageCard(message), fullWidth().also { it.bottomMargin = dp(10) })
        val form = cardColumn()
        form.addView(fieldLabel("Nom d’utilisateur"))
        val username = inputField().apply {
            hint = "Nom d’utilisateur"
            setSingleLine(true)
        }
        form.addView(username, fullWidth())
        form.addView(fieldLabel("Mot de passe"))
        val password = inputField().apply {
            hint = "Mot de passe"
            setSingleLine(true)
            inputType = android.text.InputType.TYPE_CLASS_TEXT or android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD
        }
        form.addView(password, fullWidth())
        content.addView(form, fullWidth().also { it.bottomMargin = dp(12) })
        content.addView(actionButton("Se connecter") {
            val user = username.text.toString().trim()
            val pass = password.text.toString()
            if (user.isBlank() || pass.isBlank()) {
                Toast.makeText(this, "Saisissez vos identifiants.", Toast.LENGTH_SHORT).show()
            } else {
                request("Connexion en cours…", { api.login(user, pass) }) { result ->
                    if (result.ok) {
                        CookieVault(this).save(cookies, URL(SERVER_ORIGIN))
                        statusText.text = user
                        invalidateSessionCaches()
                        NotificationScheduler.onLogin(this)
                        registerDevice()
                        refreshAccountRole { showMatches(true) }
                        rememberTutorialAccount(user)
                        queueTutorialAfterLogin()
                    } else {
                        statusText.text = "Connexion requise"
                        showLogin(result.errorMessage("Identifiants incorrects ou serveur indisponible."))
                    }
                }
            }
        }, fullWidth())
        content.addView(label(TRIAL_LOGIN_NOTE, 12f, LIME, bold = true).withMargin(top = 10))
        content.addView(secondaryButton("Créer un compte") { showRegister() }, fullWidth().also { it.topMargin = dp(8) })
        content.addView(label("Les identifiants sont envoyés au serveur de production en HTTPS.", 12f, MUTED).withMargin(top = 12))
    }

    private fun showRegister() {
        noteScreen("register") { showRegister() }
        clearContent()
        sectionTitle("Créer un compte", "Votre compte sera enregistré sur le serveur ORACXPRED")
        content.addView(messageCard(TRIAL_REGISTER_NOTE), fullWidth().also { it.bottomMargin = dp(12) })
        val form = cardColumn()
        fun input(hintText: String, password: Boolean = false): EditText = inputField().apply {
            hint = hintText
            setSingleLine(true)
            if (password) inputType = android.text.InputType.TYPE_CLASS_TEXT or android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD
        }
        form.addView(fieldLabel("Nom d’utilisateur"))
        val username = input("Nom d’utilisateur")
        form.addView(username, fullWidth())
        form.addView(fieldLabel("E-mail (facultatif)"))
        val email = input("nom@exemple.com").apply { inputType = android.text.InputType.TYPE_CLASS_TEXT or android.text.InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS }
        form.addView(email, fullWidth())
        form.addView(fieldLabel("Mot de passe"))
        val password = input("Mot de passe", true)
        form.addView(password, fullWidth())
        form.addView(fieldLabel("Confirmer le mot de passe"))
        val confirm = input("Répéter le mot de passe", true)
        form.addView(confirm, fullWidth())
        content.addView(form, fullWidth().also { it.bottomMargin = dp(12) })
        content.addView(actionButton("Créer le compte") {
            val user = username.text.toString().trim()
            val pass = password.text.toString()
            if (user.isBlank() || pass.isBlank() || pass != confirm.text.toString()) {
                Toast.makeText(this, "Vérifiez le nom d’utilisateur et la confirmation du mot de passe.", Toast.LENGTH_LONG).show()
                return@actionButton
            }
            request("Création du compte…", { api.register(user, email.text.toString().trim(), pass) }) { result ->
                if (result.ok) {
                    request("Connexion…", { api.login(user, pass) }) { login ->
                        if (login.ok) {
                            CookieVault(this).save(cookies, URL(SERVER_ORIGIN))
                            statusText.text = user
                            invalidateSessionCaches()
                            NotificationScheduler.onLogin(this)
                            registerDevice()
                            refreshAccountRole { showMatches(true) }
                            rememberTutorialAccount(user)
                            queueTutorialAfterLogin()
                        } else showLogin("Compte créé. Connectez-vous avec vos nouveaux identifiants.")
                    }
                } else {
                    showRegister()
                    content.addView(messageCard(result.errorMessage("Impossible de créer le compte. Vérifiez les champs.")), fullWidth().also { it.topMargin = dp(10) })
                }
            }
        }, fullWidth())
        content.addView(secondaryButton("Retour à la connexion") { showLogin() }, fullWidth().also { it.topMargin = dp(8) })
    }

    private fun hasSession(): Boolean = cookies.cookieStore.getCookies().any { it.name == "persistent_session_token" || it.name == "session" }

    private fun isFresh(cachedAt: Long, windowMs: Long): Boolean =
        cachedAt > 0 && System.currentTimeMillis() - cachedAt < windowMs

    /** /api/profile sert au rôle, au profil et à la page profil : un seul appel. */
    private fun profileSnapshot(force: Boolean = false): ApiResult? {
        if (!force && isFresh(profileCacheAt, PROFILE_CACHE_MS)) {
            profileCacheBody?.let { return ApiResult(true, 200, it) }
        }
        val result = runCatching { api.get("/api/profile") }.getOrNull() ?: return null
        if (result.ok && result.jsonOrNull()?.optJSONObject("profile") != null) {
            profileCacheBody = result.body
            profileCacheAt = System.currentTimeMillis()
        }
        return result
    }

    private fun accountSummary(): ApiResult? {
        if (isFresh(accountSummaryAt, ACCOUNT_CACHE_MS)) {
            accountSummaryBody?.let { return ApiResult(true, 200, it) }
        }
        val result = runCatching { api.get("/api/account/summary") }.getOrNull() ?: return null
        val json = result.jsonOrNull()
        if (result.ok && json?.optBoolean("success") == true) {
            accountSummaryBody = json.toString()
            accountSummaryAt = System.currentTimeMillis()
        }
        return result
    }

    /** Page HTML d'un match, partagée entre « cotes » et « analyse ». */
    private fun loadMatchPage(matchId: String, force: Boolean = false): ApiResult {
        val cached = matchPageHtml
        if (!force && cached != null && matchPageId == matchId && isFresh(matchPageAt, MATCH_PAGE_CACHE_MS)) {
            return ApiResult(true, 200, cached)
        }
        val result = runCatching { api.get("/match/$matchId") }.getOrNull()
            ?: return ApiResult(false, 0, "", "Impossible de joindre le serveur.")
        if (result.ok) {
            matchPageId = matchId
            matchPageHtml = result.body
            matchPageAt = System.currentTimeMillis()
        }
        return result
    }

    private fun invalidateMatchPage() {
        matchPageId = null
        matchPageHtml = null
        matchPageAt = 0L
    }

    private fun invalidateAccountSummary() {
        accountSummaryBody = null
        accountSummaryAt = 0L
    }

    /** Tout ce qui dépend du compte courant doit repartir du serveur. */
    private fun invalidateSessionCaches() {
        accountSummaryBody = null
        accountSummaryAt = 0L
        profileCacheBody = null
        profileCacheAt = 0L
        invalidateMatchPage()
    }

    private fun request(
        message: String,
        task: () -> ApiResult,
        longRunning: Boolean = false,
        showImmediately: Boolean = false,
        cancelNote: String? = null,
        done: (ApiResult) -> Unit
    ) {
        val generation = contentGeneration
        val token = CancelToken()
        val requestId = ++requestCounter
        showBusy(requestId, message, token, cancelNote)
        if (showImmediately) {
            mainHandler.removeCallbacks(busyAttach)
            attachBusyOverlay()
        }
        // Les calculs longs ont leur propre file pour ne pas geler le reste.
        (if (longRunning) longExecutor else executor).execute {
            val result = runCatching { api.withCancellation(token) { task() } }
                .getOrElse { ApiResult(false, 0, "", it.message ?: "Erreur réseau") }
            mainHandler.post {
                // Annulé par l'utilisateur : l'overlay est déjà refermé.
                if (token.cancelled) return@post
                hideBusy(requestId)
                // Un 401 signifie que le cookie ne vaut plus rien côté serveur :
                // on nettoie la session pour ne pas laisser les boutons de compte.
                if (result.status == 401 && hasSession()) expireSession()
                // La réponse arrive après un changement d'écran : on ne peint rien.
                if (generation != contentGeneration) return@post
                done(result)
            }
        }
    }

    private var pendingBusyMessage: String? = null

    private val busyTicker = object : Runnable {
        override fun run() {
            if (busyOverlay == null) return
            val seconds = ((System.currentTimeMillis() - busyStartedAt) / 1000).toInt()
            busyElapsedView?.text = when {
                seconds < 3 -> "Traitement en cours"
                seconds < 15 -> "$seconds s"
                else -> "$seconds s · certains calculs prennent jusqu’à 2 min"
            }
            mainHandler.postDelayed(this, 1000)
        }
    }

    private val busyAttach = Runnable { attachBusyOverlay() }

    private fun showBusy(requestId: Int, message: String, token: CancelToken?, cancelNote: String?) {
        busyOwner = requestId
        busyCancelToken = token
        busyCancelNote = cancelNote
        busyStartedAt = System.currentTimeMillis()
        if (busyOverlay != null) {
            busyMessageView?.text = message
            return
        }
        // Une réponse en moins de 200 ms ne doit pas faire clignoter l'écran :
        // l'overlay n'apparaît que si l'attente se prolonge.
        pendingBusyMessage = message
        mainHandler.removeCallbacks(busyAttach)
        mainHandler.postDelayed(busyAttach, 200)
    }

    private fun attachBusyOverlay() {
        if (busyOwner == 0 || busyOverlay != null || isFinishing || isDestroyed) return
        val card = cardColumn().apply {
            gravity = Gravity.CENTER_HORIZONTAL
            setPadding(dp(22), dp(22), dp(22), dp(18))
        }
        card.addView(ProgressBar(this).apply {
            isIndeterminate = true
            contentDescription = "Chargement en cours"
        }, LinearLayout.LayoutParams(dp(38), dp(38)))
        val messageView = label(pendingBusyMessage ?: "Chargement…", 15f, WHITE, bold = true).apply {
            gravity = Gravity.CENTER
            setPadding(0, dp(12), 0, 0)
        }
        card.addView(messageView, fullWidth())
        val elapsedView = label("Traitement en cours", 12f, MUTED).apply {
            gravity = Gravity.CENTER
            setPadding(0, dp(6), 0, 0)
        }
        card.addView(elapsedView, fullWidth())
        card.addView(secondaryButton("Annuler") { cancelVisibleRequest() }, fullWidth().also { it.topMargin = dp(14) })
        val overlay = FrameLayout(this).apply {
            isClickable = true
            isFocusable = true
            setBackgroundColor(0xCC000000.toInt())
            addView(card, FrameLayout.LayoutParams(-1, -2, Gravity.CENTER).apply {
                leftMargin = dp(26)
                rightMargin = dp(26)
            })
        }
        busyOverlay = overlay
        busyMessageView = messageView
        busyElapsedView = elapsedView
        addContentView(overlay, ViewGroup.LayoutParams(-1, -1))
        mainHandler.post(busyTicker)
    }

    private fun cancelVisibleRequest() {
        val token = busyCancelToken
        val note = busyCancelNote
        busyOwner = 0
        clearBusyViews()
        token?.cancel()
        Toast.makeText(this, note ?: "Chargement annulé.", Toast.LENGTH_SHORT).show()
    }

    private fun hideBusy(requestId: Int) {
        if (requestId != busyOwner) return
        busyOwner = 0
        clearBusyViews()
    }

    private fun clearBusyViews() {
        busyCancelToken = null
        busyCancelNote = null
        pendingBusyMessage = null
        mainHandler.removeCallbacks(busyAttach)
        mainHandler.removeCallbacks(busyTicker)
        busyOverlay?.let { overlay -> (overlay.parent as? ViewGroup)?.removeView(overlay) }
        busyOverlay = null
        busyMessageView = null
        busyElapsedView = null
    }
    private fun clearContent() {
        contentGeneration++
        pronosticPulse?.cancel()
        pronosticPulse = null
        realFeedComposeView?.let {
            it.disposeComposition()
            feedRenderList = null
            feedFilterButton = null
            feedFilterBadge = null
        }
        realFeedComposeView = null
        realFeedFixtureLookup = emptyMap()
        content.removeAllViews()
        worldDock?.visibility = View.GONE
        feedToolbar = null
        feedTrialBanner = null
        // Les repères du tutoriel pointent vers les vues de l'écran précédent.
        tutorialAnchors.clear()
    }

    private fun themeMode(): String = getSharedPreferences(THEME_PREFS, MODE_PRIVATE)
        // Nova est l'apparence de l'application ; « Automatique » reste
        // disponible pour suivre le mode nuit du téléphone.
        .getString(THEME_MODE_KEY, THEME_MODE_NOVA)
        ?.takeIf { it in setOf(
            THEME_MODE_SYSTEM, THEME_MODE_NOVA, THEME_MODE_LIGHT, THEME_MODE_DARK,
            THEME_MODE_MARS, THEME_MODE_AURORA, THEME_MODE_IVORY, THEME_MODE_SLATE,
            THEME_MODE_FOREST, THEME_MODE_GRAPHITE, THEME_MODE_ORACLE, THEME_MODE_NEXUS,
            THEME_MODE_NEXUS_IVORY, THEME_MODE_COMPOSE_REAL,
            THEME_MODE_ACCENT_APP, THEME_MODE_ACCENT_CYAN, THEME_MODE_ACCENT_CARMIN,
            THEME_MODE_ACCENT_ROI, THEME_MODE_ACCENT_VIOLET, THEME_MODE_ACCENT_EMERAUDE,
            THEME_MODE_ACCENT_CIEL, THEME_MODE_ACCENT_ORANGE, THEME_MODE_ACCENT_OR,
            THEME_MODE_ACCENT_ROSE
        ) }
        ?: THEME_MODE_NOVA

    private fun systemNightMode(): Boolean =
        (resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK) ==
            Configuration.UI_MODE_NIGHT_YES

    private fun paletteForMode(mode: String): Palette = when (mode) {
        THEME_MODE_NOVA, THEME_MODE_ORACLE, THEME_MODE_COMPOSE_REAL -> NOVA_PALETTE
        THEME_MODE_NEXUS -> NEXUS_PALETTE
        THEME_MODE_NEXUS_IVORY -> NEXUS_IVORY_PALETTE
        THEME_MODE_LIGHT -> LIGHT_PALETTE
        THEME_MODE_DARK -> DARK_PALETTE
        THEME_MODE_MARS -> MARS_PALETTE
        THEME_MODE_AURORA -> AURORA_PALETTE
        THEME_MODE_IVORY -> IVORY_PALETTE
        THEME_MODE_SLATE -> SLATE_PALETTE
        THEME_MODE_FOREST -> FOREST_PALETTE
        THEME_MODE_GRAPHITE -> GRAPHITE_PALETTE
        THEME_MODE_ACCENT_APP -> ACCENT_APP_PALETTE
        THEME_MODE_ACCENT_CYAN -> ACCENT_CYAN_PALETTE
        THEME_MODE_ACCENT_CARMIN -> ACCENT_CARMIN_PALETTE
        THEME_MODE_ACCENT_ROI -> ACCENT_ROI_PALETTE
        THEME_MODE_ACCENT_VIOLET -> ACCENT_VIOLET_PALETTE
        THEME_MODE_ACCENT_EMERAUDE -> ACCENT_EMERAUDE_PALETTE
        THEME_MODE_ACCENT_CIEL -> ACCENT_CIEL_PALETTE
        THEME_MODE_ACCENT_ORANGE -> ACCENT_ORANGE_PALETTE
        THEME_MODE_ACCENT_OR -> ACCENT_OR_PALETTE
        THEME_MODE_ACCENT_ROSE -> ACCENT_ROSE_PALETTE
        else -> if (systemNightMode()) DARK_PALETTE else LIGHT_PALETTE
    }

    private fun themeModeLabel(): String = when (themeMode()) {
        THEME_MODE_NOVA -> "Nova"
        THEME_MODE_ORACLE -> "Oracle"
        THEME_MODE_NEXUS -> "Nexus"
        THEME_MODE_NEXUS_IVORY -> "Nexus Ivoire"
        THEME_MODE_COMPOSE_REAL -> "Compose · Matchs réel"
        THEME_MODE_LIGHT -> "Clair"
        THEME_MODE_DARK -> "Sombre"
        THEME_MODE_MARS -> "Mars"
        THEME_MODE_AURORA -> "Aurores boréales"
        THEME_MODE_IVORY -> "Ivoire"
        THEME_MODE_SLATE -> "Ardoise"
        THEME_MODE_FOREST -> "Forêt"
        THEME_MODE_GRAPHITE -> "Graphite"
        THEME_MODE_ACCENT_APP -> "Accent rouge"
        THEME_MODE_ACCENT_CYAN -> "Accent cyan"
        THEME_MODE_ACCENT_CARMIN -> "Accent carmin"
        THEME_MODE_ACCENT_ROI -> "Accent bleu roi"
        THEME_MODE_ACCENT_VIOLET -> "Accent violet"
        THEME_MODE_ACCENT_EMERAUDE -> "Accent émeraude"
        THEME_MODE_ACCENT_CIEL -> "Accent ciel"
        THEME_MODE_ACCENT_ORANGE -> "Accent orange"
        THEME_MODE_ACCENT_OR -> "Accent or"
        THEME_MODE_ACCENT_ROSE -> "Accent rose"
        else -> "Automatique"
    }

    private fun isNightMode(): Boolean = when (themeMode()) {
        THEME_MODE_NOVA, THEME_MODE_ORACLE, THEME_MODE_NEXUS, THEME_MODE_COMPOSE_REAL, THEME_MODE_DARK, THEME_MODE_MARS, THEME_MODE_AURORA,
        THEME_MODE_FOREST, THEME_MODE_GRAPHITE, THEME_MODE_ACCENT_APP, THEME_MODE_ACCENT_CYAN,
        THEME_MODE_ACCENT_CARMIN, THEME_MODE_ACCENT_ROI, THEME_MODE_ACCENT_VIOLET,
        THEME_MODE_ACCENT_EMERAUDE, THEME_MODE_ACCENT_CIEL, THEME_MODE_ACCENT_ORANGE,
        THEME_MODE_ACCENT_OR, THEME_MODE_ACCENT_ROSE -> true
        THEME_MODE_LIGHT, THEME_MODE_IVORY, THEME_MODE_SLATE, THEME_MODE_NEXUS_IVORY -> false
        else -> systemNightMode()
    }

    private fun showThemeDialog(reopen: String) {
        val modes = arrayOf(
            THEME_MODE_SYSTEM, THEME_MODE_NOVA, THEME_MODE_ORACLE, THEME_MODE_NEXUS, THEME_MODE_NEXUS_IVORY, THEME_MODE_COMPOSE_REAL, THEME_MODE_LIGHT, THEME_MODE_IVORY,
            THEME_MODE_SLATE, THEME_MODE_DARK, THEME_MODE_MARS, THEME_MODE_AURORA,
            THEME_MODE_FOREST, THEME_MODE_GRAPHITE,
            THEME_MODE_ACCENT_APP, THEME_MODE_ACCENT_CYAN, THEME_MODE_ACCENT_CARMIN,
            THEME_MODE_ACCENT_ROI, THEME_MODE_ACCENT_VIOLET, THEME_MODE_ACCENT_EMERAUDE,
            THEME_MODE_ACCENT_CIEL, THEME_MODE_ACCENT_ORANGE, THEME_MODE_ACCENT_OR,
            THEME_MODE_ACCENT_ROSE
        )
        val labels = arrayOf(
            "Automatique · suivre le système",
            "Nova · nuit spatiale, cyan et violet",
            "Oracle · nouvelle disposition : orbe central, matchs en orbite",
            "Nexus · prisme central, obsidienne, or et teal",
            "Nexus Ivoire · même prisme, sur parchemin clair",
            "Compose · nouvelle disposition des matchs réels uniquement",
            "Clair",
            "Ivoire · papier chaud et encre verte",
            "Ardoise · gris bleuté, sobre",
            "Sombre",
            "Mars · sable, rouille et ciel poussiéreux",
            "Aurores boréales · cyan, vert et violet",
            "Forêt · sous-bois, cuivre et canopée",
            "Graphite · monochrome, accents blancs",
            "Accent rouge · énergie et alertes",
            "Accent cyan · moderne et contrasté",
            "Accent carmin · rouge profond",
            "Accent bleu roi · institutionnel",
            "Accent violet · créatif et vif",
            "Accent émeraude · calme et réussite",
            "Accent ciel · lumineux et frais",
            "Accent orange · chaleureux et dynamique",
            "Accent or · premium et élégant",
            "Accent rose · doux et affirmé"
        )
        AlertDialog.Builder(this)
            .setTitle("Apparence")
            .setSingleChoiceItems(labels, modes.indexOf(themeMode()).coerceAtLeast(0)) { dialog, which ->
                dialog.dismiss()
                applyThemeMode(modes[which], reopen)
            }
            .setNegativeButton("Annuler", null)
            .show()
    }

    private fun applyThemeMode(mode: String, reopen: String) {
        val target = paletteForMode(mode)
        getSharedPreferences(THEME_PREFS, MODE_PRIVATE).edit().putString(THEME_MODE_KEY, mode).apply()
        // Nova, Oracle et Compose partagent la palette mais pas la disposition.
        if (palette === target && oracleUi == (mode == THEME_MODE_ORACLE) &&
            nexusUi == (mode == THEME_MODE_NEXUS || mode == THEME_MODE_NEXUS_IVORY) &&
            composeRealUi == (mode == THEME_MODE_COMPOSE_REAL)) {
            // Même apparence effective : inutile de recréer l’activité, on
            // rafraîchit seulement le libellé affiché dans les menus.
            if (reopen == "profile") showMore() else showSettings()
            return
        }
        intent.putExtra(EXTRA_REOPEN_SCREEN, reopen)
        recreate()
    }

    private fun configureSystemBars() {
        window.statusBarColor = NAVY
        // Avant Android 8.0, les icônes de navigation ne peuvent pas être assombries :
        // on garde donc une barre foncée pour rester lisible.
        window.navigationBarColor = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) NAVY
                                    else Color.rgb(39, 49, 73)
        if (Build.VERSION.SDK_INT >= 29) window.isNavigationBarContrastEnforced = false
        // En thème sombre, les icônes système doivent rester claires.
        val lightIcons = !isNightMode()
        if (Build.VERSION.SDK_INT >= 30) {
            window.decorView.windowInsetsController?.setSystemBarsAppearance(
                if (lightIcons) WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS or
                    WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS else 0,
                WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS or
                    WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS
            )
        } else {
            @Suppress("DEPRECATION")
            window.decorView.systemUiVisibility = if (lightIcons)
                View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR or
                    (if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR else 0)
            else 0
        }
    }

    private fun pillBackground(color: Int): GradientDrawable = GradientDrawable().apply {
        setColor(color)
        cornerRadius = dp(30).toFloat()
    }

    private fun roundedFill(color: Int, radius: Int): GradientDrawable = GradientDrawable().apply {
        setColor(color)
        cornerRadius = dp(radius).toFloat()
    }

    private fun softBox(radius: Int): GradientDrawable = GradientDrawable().apply {
        setColor(SOFT)
        cornerRadius = dp(radius).toFloat()
        setStroke(dp(1), LINE)
    }

    /** Coins coupés façon HUD Nexus : deux angles francs, deux arrondis. */
    private fun nexusCorners(radius: Int): FloatArray {
        val big = dp(radius).toFloat()
        val cut = dp(5).toFloat()
        // Ordre : haut-gauche, haut-droit, bas-droit, bas-gauche (x2 pour les rayons).
        return floatArrayOf(big, big, cut, cut, big, big, cut, cut)
    }

    private fun nexusCardColumn(): LinearLayout = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        setPadding(dp(16), dp(15), dp(16), dp(15))
        background = GradientDrawable().apply {
            setColor(PANEL)
            cornerRadii = nexusCorners(18)
            setStroke(dp(1), LINE)
        }
        elevation = dp(2).toFloat()
    }

    private fun nexusSoftBox(radius: Int): GradientDrawable = GradientDrawable().apply {
        setColor(SOFT)
        cornerRadii = nexusCorners(radius)
        setStroke(dp(1), LINE)
    }

    private fun profileHeaderCard(compact: Boolean = false): View {
        val card = cardColumn()
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        row.addView(avatarView(profileAvatarUrl, profileDisplayName, 64), LinearLayout.LayoutParams(dp(64), dp(64)))
        val details = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(12), 0, 0, 0)
        }
        if (compact) {
            details.addView(label("Photo de profil", 14f, WHITE, bold = true))
            details.addView(label(
                if (profileAvatarUrl.isNullOrBlank()) "Ajoutez une photo depuis Mon profil" else "Synchronisée avec votre compte",
                11f,
                MUTED
            ).withMargin(top = 4))
        } else {
            details.addView(label(profileDisplayName.ifBlank { "Mon profil" }, 17f, WHITE, bold = true))
            details.addView(label(
                if (profileAvatarUrl.isNullOrBlank()) "Aucune photo de profil synchronisée" else "Photo de profil synchronisée",
                11f,
                MUTED
            ).withMargin(top = 4))
        }
        row.addView(details, LinearLayout.LayoutParams(0, -2, 1f))
        card.addView(row)
        return card
    }

    /** Ouvre la galerie puis envoie l’image choisie directement au serveur. */
    private fun pickProfilePhoto(returnToPortal: Boolean = false) {
        if (!hasSession()) {
            showLogin("Connectez-vous pour changer votre photo de profil.")
            return
        }
        pendingProfilePhotoReturn = if (returnToPortal) {
            { if (hasSession()) openPortal("/profile") else showMore() }
        } else {
            { showMore() }
        }
        val picker = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
            addCategory(Intent.CATEGORY_OPENABLE)
            type = "image/*"
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }
        if (!runCatching { startActivityForResult(picker, REQUEST_PROFILE_IMAGE) }.isSuccess) {
            pendingProfilePhotoReturn = null
            Toast.makeText(this, "Aucune galerie disponible sur cet appareil.", Toast.LENGTH_LONG).show()
        }
    }

    private fun uploadProfilePhoto(uri: Uri) {
        request("Envoi de la photo…", {
            val mime = contentResolver.getType(uri)?.lowercase().orEmpty()
            if (mime !in PROFILE_PHOTO_MIMES) {
                throw IllegalStateException("Format non pris en charge. Choisissez une image PNG, JPG, GIF ou WebP.")
            }
            val bytes = contentResolver.openInputStream(uri)?.use { it.readBytes() }
                ?: throw IllegalStateException("Impossible de lire l’image sélectionnée.")
            if (bytes.isEmpty() || bytes.size > MAX_PROFILE_PHOTO_BYTES) {
                throw IllegalStateException("La photo doit peser 5 Mo maximum.")
            }
            val name = (uri.lastPathSegment ?: "photo").substringAfterLast('/')
            api.postMultipart("/api/profile/photo", emptyMap(), "photo", name, mime, bytes)
        }) { result ->
            val json = result.jsonOrNull()
            val accepted = result.ok && !(json?.has("success") == true && !json.optBoolean("success"))
            if (!accepted) {
                val error = json?.optString("error")?.takeIf(String::isNotBlank)
                    ?: result.errorMessage("Photo refusée par le serveur.")
                Toast.makeText(this, error, Toast.LENGTH_LONG).show()
                return@request
            }
            applyProfileAvatar(json?.optString("avatar_url"))
            Toast.makeText(this, "Photo de profil mise à jour.", Toast.LENGTH_SHORT).show()
            val next = pendingProfilePhotoReturn
            pendingProfilePhotoReturn = null
            next?.invoke()
        }
    }

    private fun applyProfileAvatar(url: String?) {
        val next = url?.takeIf { it.isNotBlank() && it != "null" }?.let {
            // L’adresse de l’avatar ne change pas d’un envoi à l’autre :
            // un paramètre de version empêche de resservir l’ancienne image du cache.
            it + (if (it.contains('?')) "&" else "?") + "v=" + System.currentTimeMillis()
        }
        val previous = profileAvatarUrl
        profileAvatarUrl = next
        listOfNotNull(previous, next, next?.substringBefore('?')).forEach { key ->
            logoCache.remove(key)
            logoFailed.remove(key)
            runCatching { logoDiskFile(key).delete() }
        }
        invalidateSessionCaches()
    }

    private fun avatarView(url: String?, name: String, sizeDp: Int): View {
        val frame = FrameLayout(this).apply {
            background = GradientDrawable().apply {
                shape = GradientDrawable.OVAL
                setColor(SOFT_PURPLE)
                setStroke(dp(1), LINE)
            }
            clipToOutline = true
            outlineProvider = object : ViewOutlineProvider() {
                override fun getOutline(view: View, outline: Outline) {
                    outline.setOval(0, 0, view.width, view.height)
                }
            }
        }
        frame.addView(TextView(this).apply {
            text = name.trim().take(1).uppercase().ifBlank { "?" }
            textSize = sizeDp * 0.38f
            setTextColor(ACCENT_DARK)
            gravity = Gravity.CENTER
            typeface = Typeface.DEFAULT_BOLD
        }, FrameLayout.LayoutParams(-1, -1))
        if (!url.isNullOrBlank()) {
            val image = ImageView(this).apply {
                scaleType = ImageView.ScaleType.CENTER_CROP
                contentDescription = "Photo de profil"
            }
            frame.addView(image, FrameLayout.LayoutParams(-1, -1))
            loadLogo(url, image)
        }
        return frame
    }

    private fun inputField(): EditText = EditText(this).apply {
        setTextColor(WHITE)
        setHintTextColor(INPUT_HINT)
        textSize = 14f
        setPadding(dp(12), dp(10), dp(12), dp(10))
        background = softBox(11)
        minHeight = dp(48)
    }

    private fun primaryButtonBackground(): android.graphics.drawable.StateListDrawable {
        val enabled = GradientDrawable(GradientDrawable.Orientation.TL_BR, intArrayOf(GRADIENT_START, GRADIENT_END)).apply {
            cornerRadius = dp(12).toFloat()
        }
        val disabled = GradientDrawable().apply {
            setColor(palette.disabled)
            cornerRadius = dp(12).toFloat()
        }
        return android.graphics.drawable.StateListDrawable().apply {
            addState(intArrayOf(-android.R.attr.state_enabled), disabled)
            addState(intArrayOf(), enabled)
        }
    }

    private fun sectionTitle(title: String, subtitle: String): TextView {
        val titleView = label(title, 24f, WHITE, bold = true).apply {
            letterSpacing = -0.02f
            if (Build.VERSION.SDK_INT >= 28) isAccessibilityHeading = true
        }
        content.addView(titleView)
        content.addView(label(subtitle, 13f, MUTED).withMargin(top = 5, bottom = 16))
        return titleView
    }

    private fun cardColumn(): LinearLayout = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        setPadding(dp(16), dp(15), dp(16), dp(15))
        background = GradientDrawable().apply {
            setColor(PANEL)
            cornerRadius = dp(18).toFloat()
            setStroke(dp(1), LINE)
        }
        elevation = dp(2).toFloat()
    }

    private fun messageCard(text: String): View = cardColumn().apply { addView(label(text, 14f, WHITE)) }

    private fun fieldLabel(text: String): TextView = label(text, 12f, MUTED, bold = true).withMargin(top = 12, bottom = 6)

    private fun spinner(items: List<String>, title: String = "Choisir une option"): BottomSheetSpinner = BottomSheetSpinner(this, items, title).apply {
        val arrow = resources.getDrawable(android.R.drawable.arrow_down_float, theme).mutate().apply {
            setTint(MUTED)
        }
        val layer = android.graphics.drawable.LayerDrawable(arrayOf(softBox(11), arrow))
        layer.setLayerGravity(1, Gravity.END or Gravity.CENTER_VERTICAL)
        layer.setLayerInset(1, 0, 0, dp(12), 0)
        background = layer
        setPadding(dp(10), 0, dp(32), 0)
        minimumHeight = dp(52)
        dropDownVerticalOffset = dp(2)
    }

    private fun actionButton(text: String, action: () -> Unit): Button = Button(this).apply {
        this.text = text
        isAllCaps = false
        textSize = 14f
        maxLines = 3
        gravity = Gravity.CENTER
        typeface = Typeface.create(if (novaUi) "sans-serif-condensed" else "sans-serif-medium", Typeface.BOLD)
        setTextColor(android.content.res.ColorStateList(
            arrayOf(intArrayOf(-android.R.attr.state_enabled), intArrayOf()),
            intArrayOf(MUTED, palette.onGradient)
        ))
        minHeight = dp(48)
        minimumHeight = dp(48)
        setPadding(dp(16), dp(10), dp(16), dp(10))
        background = primaryButtonBackground()
        elevation = dp(1).toFloat()
        stateListAnimator = null
        isFocusable = true
        setOnClickListener { action() }
        tactile(0.97f)
    }

    private fun secondaryButton(text: String, action: () -> Unit): Button = actionButton(text, action).apply {
        setTextColor(ACCENT_DARK)
        background = GradientDrawable().apply {
            setColor(SOFT_PURPLE)
            cornerRadius = dp(12).toFloat()
            setStroke(dp(1), LINE)
        }
        elevation = 0f
    }

    private fun dangerButton(text: String, action: () -> Unit): Button = secondaryButton(text, action).apply {
        setTextColor(DANGER)
        background = GradientDrawable().apply {
            setColor(palette.dangerSurface)
            cornerRadius = dp(12).toFloat()
            setStroke(dp(1), palette.dangerBorder)
        }
    }

    private fun label(text: String, size: Float, color: Int, bold: Boolean = false): TextView = TextView(this).apply {
        this.text = text
        textSize = size
        setTextColor(color)
        // Nova parle en condensation : les libellés gras prennent une
        // grotesque étroite, les textes courants restent en sans-serif.
        val family = when {
            bold && novaUi -> "sans-serif-condensed"
            bold -> "sans-serif-medium"
            else -> "sans-serif"
        }
        typeface = Typeface.create(family, if (bold) Typeface.BOLD else Typeface.NORMAL)
    }

    private fun TextView.withMargin(top: Int = 0, bottom: Int = 0): TextView = apply {
        layoutParams = LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(top); bottomMargin = dp(bottom) }
    }

    private fun fullWidth(): LinearLayout.LayoutParams = LinearLayout.LayoutParams(-1, -2)
    private fun dp(value: Int): Int = (value * resources.displayMetrics.density).toInt()

    /** Apparition commune : la vue se pose en glissant de quelques pixels,
     *  décalée par son rang pour une cascade courte. Au-delà des dix premières
     *  cartes le rang est plafonné, sinon l'attente deviendrait perceptible. */
    private fun View.riseIn(order: Int = 0, stepMs: Long = 55L, distanceDp: Int = 18, durationMs: Long = 280L) {
        alpha = 0f
        translationY = dp(distanceDp).toFloat()
        animate().alpha(1f).translationY(0f)
            .setStartDelay(order.coerceIn(0, 8) * stepMs)
            .setDuration(durationMs)
            .setInterpolator(DecelerateInterpolator(1.6f))
            .start()
    }

    /** Retour tactile : l'élément s'enfonce sous le doigt puis revient avec un
     *  léger dépassement. Le listener renvoie false pour ne pas avaler le clic. */
    private fun View.tactile(scale: Float = 0.96f) {
        setOnTouchListener { view, event ->
            when (event.actionMasked) {
                MotionEvent.ACTION_DOWN -> view.animate()
                    .scaleX(scale).scaleY(scale)
                    .setDuration(90L)
                    .setInterpolator(DecelerateInterpolator())
                    .start()
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> view.animate()
                    .scaleX(1f).scaleY(1f)
                    .setDuration(170L)
                    .setInterpolator(OvershootInterpolator(1.5f))
                    .start()
            }
            false
        }
    }

    /** Fondu court du contenu à chaque changement d'onglet. Les vues créées
     *  pendant la transition en héritent, l'effet tient donc aussi quand la
     *  page finit de se remplir après le réseau. */
    private fun beginScreenTransition() {
        content.animate().cancel()
        content.alpha = 0.55f
        content.translationY = dp(10).toFloat()
        content.animate().alpha(1f).translationY(0f)
            .setDuration(220L)
            .setInterpolator(DecelerateInterpolator(1.4f))
            .start()
    }

    private val isWideLayout: Boolean
        get() = resources.configuration.screenWidthDp >= 700

    private fun contentSidePadding(): Int {
        val widthDp = resources.configuration.screenWidthDp
        val base = if (resources.configuration.orientation == Configuration.ORIENTATION_LANDSCAPE) 16 else 18
        val maxContentDp = if (widthDp >= 1000) 900 else 820
        val extra = ((widthDp - maxContentDp) / 2).coerceAtLeast(0)
        return dp(base + extra)
    }

    private fun responsiveHeight(base: Int, extraAtDoubleScale: Int): Int {
        val scale = resources.configuration.fontScale.coerceIn(1f, 2.2f)
        return dp((base + (scale - 1f) * extraAtDoubleScale).toInt())
    }

    private fun kickoff(seconds: Long): String = if (seconds <= 0) "Heure indisponible" else runCatching {
        java.text.SimpleDateFormat("dd/MM · HH:mm", java.util.Locale.getDefault()).apply {
            timeZone = java.util.TimeZone.getTimeZone("UTC")
        }.format(java.util.Date(seconds * 1000)) + " UTC"
    }.getOrDefault("Heure indisponible")

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        val messageId = intent.getStringExtra(EXTRA_NOTIFICATION_ID)
        val route = intent.getStringExtra(EXTRA_NOTIFICATION_ROUTE)
        intent.removeExtra(EXTRA_NOTIFICATION_ID)
        intent.removeExtra(EXTRA_NOTIFICATION_ROUTE)
        if (!messageId.isNullOrBlank()) {
            // Une alerte liée à un message stocké ouvre sa fiche, pas un écran générique.
            if (hasSession()) showMessageDetail(messageId.toIntOrNull() ?: 0)
            else showNotifications()
            return
        }
        if (!route.isNullOrBlank()) navigateNative(route)
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        pendingUpdate?.let { info ->
            outState.putString(STATE_UPDATE_VERSION, info.version)
            outState.putLong(STATE_UPDATE_CODE, info.versionCode)
            outState.putString(STATE_UPDATE_URL, info.downloadUrl)
            outState.putString(STATE_UPDATE_SHA, info.sha256)
            outState.putLong(STATE_UPDATE_SIZE, info.sizeBytes)
        }
    }

    override fun onResume() {
        super.onResume()
        refreshMessagesBadge()
        // Le flux reprend son rafraîchissement automatique au retour au premier plan.
        if (currentRoute == "home") scheduleFeedAutoRefresh()
        else if (currentRoute == "oracle") scheduleOracleRefresh()
        // La surveillance ne mesure que le temps réellement passé à l'écran.
        presenceForeground = true
        startPresencePulse()
        // Certains réglages OEM ne renvoient pas onActivityResult : si
        // l'autorisation vient d'être accordée, la mise à jour reprend ici.
        resumePendingUpdateIfAllowed()
        // Une application peut rester ouverte plusieurs jours : on revérifie la
        // version au retour au premier plan, sans requête si le dernier contrôle
        // date de moins de 30 min.
        checkForAppUpdate()
    }

    private fun resumePendingUpdateIfAllowed() {
        val info = pendingUpdate ?: return
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && !packageManager.canRequestPackageInstalls()) return
        pendingUpdate = null
        downloadUpdateApk(info)
    }

    override fun onPause() {
        // Aucun appel réseau pendant que l'écran est en arrière-plan.
        feedAutoRunnable?.let { feedRefreshHandler.removeCallbacks(it) }
        oracleRefreshRunnable?.let { feedRefreshHandler.removeCallbacks(it) }
        presenceForeground = false
        stopPresencePulse()
        // Le worker restaure ces cookies chiffrés pour interroger le serveur en
        // arrière-plan, sans conserver le mot de passe.
        runCatching { CookieVault(this).save(cookies, URL(SERVER_ORIGIN)) }
        super.onPause()
    }

    override fun onDestroy() {
        feedAutoRunnable?.let { feedRefreshHandler.removeCallbacks(it) }
        oracleRefreshRunnable?.let { feedRefreshHandler.removeCallbacks(it) }
        stopPresencePulse()
        (tutorialOverlay?.parent as? ViewGroup)?.removeView(tutorialOverlay)
        tutorialOverlay = null
        tutorialPending = false
        adminWebView?.stopLoading()
        adminWebView?.destroy()
        adminWebView = null
        busyCancelToken?.cancel()
        pronosticPulse?.cancel()
        pronosticPulse = null
        clearBusyViews()
        // Ferme les fenêtres de mise à jour et interrompt le téléchargement en
        // cours : sans cela, une rotation laisserait une fenêtre orpheline.
        updateDownloadId++
        pendingUpdate = null
        updateCheckInFlight = false
        runCatching { updateDialog?.dismiss() }
        runCatching { updateProgress?.dismiss() }
        updateDialog = null
        updateProgress = null
        updateExecutor.shutdownNow()
        executor.shutdownNow()
        accountExecutor.shutdownNow()
        longExecutor.shutdownNow()
        logoExecutor.shutdownNow()
        super.onDestroy()
    }

    // ------------------------------------------------------------------
    // Tutoriel de prise en main : spotlight sur les vues réelles.
    // ------------------------------------------------------------------

    private data class TutorialStep(
        val title: String,
        val body: String,
        val anchor: () -> View?,
        val prepare: () -> Unit = {}
    )

    private fun tutorialPrefs() = getSharedPreferences(THEME_PREFS, MODE_PRIVATE)

    /** Retient le compte courant ; sans compte, l'état reste commun à l'appareil. */
    private fun rememberTutorialAccount(username: String) {
        val account = tutorialAccount(username)
        val prefs = tutorialPrefs()
        if (prefs.getString(TUTORIAL_ACCOUNT_KEY, "") == account) return
        prefs.edit().putString(TUTORIAL_ACCOUNT_KEY, account).apply()
        // Reprend la progression enregistrée avant le suivi par compte, puis
        // retire l'ancienne clé commune pour qu'un autre compte ne l'hérite pas.
        val doneKey = "${TUTORIAL_DONE_KEY}_$account"
        val legacyDone = prefs.getBoolean(TUTORIAL_DONE_KEY, false)
        val legacyStep = prefs.getInt(TUTORIAL_STEP_KEY, 0)
        if (account.isNotBlank() && !prefs.contains(doneKey) && (legacyDone || legacyStep > 0)) {
            prefs.edit()
                .putBoolean(doneKey, legacyDone)
                .putInt("${TUTORIAL_STEP_KEY}_$account", legacyStep)
                .remove(TUTORIAL_DONE_KEY)
                .remove(TUTORIAL_STEP_KEY)
                .apply()
        }
    }

    private fun tutorialAccount(username: String = ""): String {
        val raw = username.ifBlank { tutorialPrefs().getString(TUTORIAL_ACCOUNT_KEY, "").orEmpty() }
        return raw.trim().lowercase(java.util.Locale.ROOT)
    }

    private fun tutorialKey(base: String): String {
        val account = tutorialAccount()
        return if (account.isBlank()) base else "${base}_$account"
    }

    private fun tutorialDone(): Boolean = tutorialPrefs().getBoolean(tutorialKey(TUTORIAL_DONE_KEY), false)

    private fun saveTutorialProgress(step: Int) {
        tutorialPrefs().edit().putInt(tutorialKey(TUTORIAL_STEP_KEY), step).apply()
    }

    /** Proposé une seule fois, après une connexion réussie ; la reprise suit l'étape quittée. */
    private fun queueTutorialAfterLogin() {
        if (tutorialDone()) return
        tutorialPending = true
        // Si le flux tarde ou échoue, la visite démarre quand même.
        mainHandler.postDelayed({
            if (tutorialPending && !isFinishing && !isDestroyed) {
                tutorialPending = false
                launchTutorial(resume = true)
            }
        }, 4_000)
    }

    private fun consumePendingTutorial() {
        if (!tutorialPending) return
        tutorialPending = false
        mainHandler.postDelayed({
            if (!isFinishing && !isDestroyed) launchTutorial(resume = true)
        }, 350)
    }

    private fun launchTutorial(resume: Boolean = false) {
        if (tutorialOverlay != null || isFinishing || isDestroyed) return
        (getSystemService(Context.INPUT_METHOD_SERVICE) as? android.view.inputmethod.InputMethodManager)
            ?.hideSoftInputFromWindow(window.decorView.windowToken, 0)
        if (currentRoute != "home") showMatches(true)
        feedScroll?.scrollTo(0, 0)
        val saved = if (resume) tutorialPrefs().getInt(tutorialKey(TUTORIAL_STEP_KEY), 0) else 0
        if (!resume) saveTutorialProgress(0)
        mainHandler.postDelayed({
            if (isFinishing || isDestroyed || tutorialOverlay != null) return@postDelayed
            val steps = tutorialSteps()
            val overlay = TutorialOverlay(steps)
            tutorialOverlay = overlay
            addContentView(overlay, ViewGroup.LayoutParams(-1, -1))
            overlay.alpha = 0f
            overlay.animate().alpha(1f).setDuration(220).start()
            overlay.start(saved.coerceIn(0, steps.lastIndex))
        }, 300)
    }

    private fun tutorialSteps(): List<TutorialStep> = listOf(
        TutorialStep(
            "Bienvenue dans ORACXPRED",
            "ORACXPRED rassemble le flux des matchs, les pronostics des moteurs d’IA et le suivi de vos sélections. Cette courte visite vous montre où trouver chaque fonction. Vous pourrez la revoir à tout moment depuis Profil › Tutoriel de prise en main.",
            { null }
        ),
        TutorialStep(
            "Se repérer",
            "La barre du bas commande l’application : Matchs (le flux), Pronostics (générer un coupon), Analyses (verdict d’un match), Suivi (vos sélections et résultats) et Profil (compte, crédits et réglages). L’onglet Suivi n’apparaît qu’une fois connecté.",
            { navBar }
        ),
        TutorialStep(
            "Le flux des matchs",
            "Cet écran liste les rencontres collectées, avec leur statut (EN DIRECT, À VENIR…) et les cotes 1-X-2. Tirez la liste vers le bas pour l’actualiser : elle se rafraîchit aussi seule toutes les minutes en haut de page, et s’allonge automatiquement quand vous faites défiler.",
            { tutorialAnchors["feed.title"] },
            {
                if (currentRoute != "home") showMatches(true)
                feedScroll?.scrollTo(0, 0)
            }
        ),
        TutorialStep(
            "Filtrer les matchs",
            "Un seul bouton regroupe les filtres : sport, statut (En direct, À venir, Terminés) et ligues, avec recherche et sélection multiple. Le badge indique le nombre de critères actifs et « Afficher les matchs » annonce le nombre de résultats.",
            { feedFilterButton },
            {
                if (currentRoute != "home") showMatches(true)
                feedScroll?.scrollTo(0, 0)
            }
        ),
        TutorialStep(
            "Explorer un match",
            "Chaque carte affiche l’affiche, l’état et les cotes 1-X-2. « Analyser ce match » ouvre le verdict des moteurs puis l’analyse détaillée. « Détails » résume la rencontre et permet de suivre le match, de créer son image ou de poser une question à l’assistant.",
            { tutorialAnchors["feed.card"] }
        ),
        TutorialStep(
            "Suivre un match",
            "Dans le détail d’un match, « Suivre ce match » l’ajoute à votre onglet Suivi et programme un rappel du coup d’envoi. Les autres actions permettent de consulter les cotes, créer l’affiche, partager le lien ou interroger l’assistant.",
            { tutorialAnchors["match.follow"] ?: tutorialAnchors["feed.card"] },
            {
                val match = currentMatches.optJSONObject(0)
                if (match != null) {
                    showMatchDetail(match)
                    feedScroll?.scrollTo(0, 0)
                } else if (currentRoute != "home") {
                    showMatches(true)
                }
            }
        ),
        TutorialStep(
            "Générer un pronostic",
            "Choisissez la famille de ligues, le marché, le moteur et le niveau de risque, puis « Générer le coupon ». Le bandeau du haut indique vos prédictions restantes ou l’essai gratuit ; chaque génération consomme un crédit après confirmation.",
            { tutorialAnchors["coupon.generate"] ?: tutorialAnchors["coupon.balance"] },
            {
                if (currentRoute != "coupon") showCouponForm()
                feedScroll?.scrollTo(0, 0)
            }
        ),
        TutorialStep(
            "Les analyses IA",
            "Sélectionnez un match pour lancer son analyse : verdict des moteurs, « Lecture en clair », probabilités 1X2, marchés secondaires, détail par moteur et données historiques. Patterno peut ensuite expliquer l’analyse avec des mots simples.",
            { tutorialAnchors["analysis.intro"] ?: navItems["analysis"] },
            { showAnalysisHub() }
        ),
        TutorialStep(
            "Le suivi des sélections",
            "L’onglet Suivi rassemble vos sélections suivies, leur résultat et les matchs surveillés, avec un bilan par ligue et un export CSV. « Actualiser le suivi » synchronise les derniers résultats.",
            { navItems["tracking"] }
        ),
        TutorialStep(
            "Profil, crédits et alertes",
            "Votre Profil réunit les statistiques du compte, « Crédits et forfaits » pour recharger des prédictions, « Messages » pour les résultats et informations du compte, et « Paramètres et sécurité ». La rubrique Services contient l’apparence (Nova, Clair, Ivoire, Ardoise, Sombre, Mars, Aurores boréales, Forêt ou Graphite) et ce tutoriel.",
            { tutorialAnchors["profile.account"] ?: tutorialAnchors["profile.services"] },
            { if (tutorialAnchors["profile.account"] == null) showMore() }
        ),
        TutorialStep(
            "Crédits et alertes",
            "« Crédits et forfaits » affiche votre solde et permet de recharger des prédictions. Juste en dessous, « Messages » réunit les résultats de coupons, les scores des matchs suivis et les informations du compte ; « Réglages des alertes » choisit les alertes reçues. Les alertes système se choisissent aussi dans les paramètres Android de l’application.",
            { tutorialAnchors["profile.credits"] ?: tutorialAnchors["profile.account"] },
            { if (tutorialAnchors["profile.credits"] == null) showMore() }
        ),
        TutorialStep(
            "Vous êtes prêt",
            "Le tutoriel ne se relancera plus automatiquement après connexion. Pour le revoir, ouvrez Profil › Tutoriel de prise en main. Vous pouvez dès maintenant générer votre premier coupon, ou terminer la visite et explorer l’application à votre rythme.",
            { null }
        )
    )

    private fun anchorOrNull(view: View?): View? =
        view?.takeIf { it.isAttachedToWindow && it.width > 0 && it.height > 0 }

    private fun View.descendsFrom(ancestor: View): Boolean {
        var current: View? = this
        while (current != null) {
            if (current === ancestor) return true
            current = current.parent as? View
        }
        return false
    }

    private fun tutorialButton(text: String, primary: Boolean): TextView =
        label(text, 13f, if (primary) PANEL else ACCENT_DARK, bold = true).apply {
            gravity = Gravity.CENTER
            setPadding(dp(16), 0, dp(16), 0)
            background = if (primary) GradientDrawable().apply {
                setColor(LIME)
                cornerRadius = dp(12).toFloat()
            } else softBox(12)
            isClickable = true
            isFocusable = true
            minWidth = dp(88)
            minHeight = dp(42)
        }

    private inner class TutorialOverlay(private val steps: List<TutorialStep>) : FrameLayout(this) {
        private val spotlight = SpotlightView()
        private val bubble = LinearLayout(this@MainActivity)
        private val stepLabel = label("", 11f, LIME, bold = true)
        private val titleLabel = label("", 18f, WHITE, bold = true)
        private val bodyLabel = label("", 13f, MUTED).apply { setLineSpacing(dp(3).toFloat(), 1f) }
        private val skipButton = label("Ignorer", 12f, MUTED, bold = true).apply {
            setPadding(dp(8), dp(8), dp(2), dp(8))
            isClickable = true
            isFocusable = true
            contentDescription = "Ignorer le tutoriel"
        }
        private val prevButton = tutorialButton("Précédent", false)
        private val nextButton = tutorialButton("Suivant", true)
        private val progressRow = LinearLayout(this@MainActivity)
        private val finalCta = tutorialButton("Générer mon premier coupon", true)
        private var index = -1
        private var aim: RectF? = null
        private var finished = false
        private var holeAnimator: ValueAnimator? = null
        private val ticker = object : Runnable {
            override fun run() {
                if (!isAttachedToWindow || finished) return
                position()
                postDelayed(this, 350)
            }
        }

        init {
            isClickable = true
            setOnClickListener { }
            addView(spotlight, LayoutParams(-1, -1))
            buildBubble()
            addView(bubble, LayoutParams(dp(240), -2))
        }

        fun start(startIndex: Int) {
            go(startIndex)
            postDelayed(ticker, 350)
        }

        fun hasPrevious(): Boolean = index > 0

        fun previous() {
            if (index > 0) go(index - 1)
        }

        fun dismiss(skipped: Boolean) {
            if (finished) return
            finished = true
            tutorialPending = false
            removeCallbacks(ticker)
            holeAnimator?.cancel()
            saveTutorialProgress(0)
            tutorialPrefs().edit().putBoolean(tutorialKey(TUTORIAL_DONE_KEY), true).apply()
            animate().alpha(0f).setDuration(180).withEndAction {
                (parent as? ViewGroup)?.removeView(this)
                if (tutorialOverlay === this) tutorialOverlay = null
                Toast.makeText(
                    this@MainActivity,
                    if (skipped) "Tutoriel ignoré. Vous pouvez le revoir depuis Profil."
                    else "Tutoriel terminé. Retrouvez-le dans Profil › Tutoriel de prise en main.",
                    Toast.LENGTH_LONG
                ).show()
            }.start()
        }

        private fun buildBubble() {
            bubble.orientation = LinearLayout.VERTICAL
            bubble.setPadding(dp(18), dp(15), dp(18), dp(14))
            bubble.background = GradientDrawable().apply {
                setColor(PANEL)
                cornerRadius = dp(18).toFloat()
                setStroke(dp(1), LINE)
            }
            bubble.elevation = dp(14).toFloat()
            bubble.isClickable = true
            val header = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
            }
            header.addView(stepLabel, LinearLayout.LayoutParams(0, -2, 1f))
            skipButton.setOnClickListener { dismiss(skipped = true) }
            header.addView(skipButton)
            bubble.addView(header)
            progressRow.orientation = LinearLayout.HORIZONTAL
            steps.indices.forEach { i ->
                progressRow.addView(View(this@MainActivity), LinearLayout.LayoutParams(0, -1, 1f).apply {
                    rightMargin = if (i == steps.lastIndex) 0 else dp(4)
                })
            }
            bubble.addView(progressRow, LinearLayout.LayoutParams(-1, dp(3)).apply { topMargin = dp(10) })
            titleLabel.setPadding(0, dp(4), 0, 0)
            bubble.addView(titleLabel)
            bodyLabel.setPadding(0, dp(6), 0, 0)
            bubble.addView(bodyLabel)
            finalCta.visibility = View.GONE
            finalCta.setOnClickListener {
                if (finished) return@setOnClickListener
                dismiss(skipped = false)
                // Laisse le fondu de l'overlay se terminer avant d'ouvrir Pronostics.
                mainHandler.postDelayed({
                    if (!isFinishing && !isDestroyed) showCouponForm()
                }, 260)
            }
            bubble.addView(finalCta, LinearLayout.LayoutParams(-1, dp(44)).apply { topMargin = dp(14) })
            val footer = LinearLayout(this@MainActivity).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
            }
            prevButton.setOnClickListener { previous() }
            nextButton.setOnClickListener {
                if (index >= steps.lastIndex) dismiss(skipped = false) else go(index + 1)
            }
            footer.addView(View(this@MainActivity), LinearLayout.LayoutParams(0, dp(1), 1f))
            footer.addView(prevButton, LinearLayout.LayoutParams(-2, dp(42)))
            footer.addView(nextButton, LinearLayout.LayoutParams(-2, dp(42)).apply { leftMargin = dp(8) })
            bubble.addView(footer, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(14) })
        }

        private fun go(target: Int) {
            if (target !in steps.indices) return
            index = target
            val step = steps[target]
            saveTutorialProgress(target)
            step.prepare()
            stepLabel.text = "ÉTAPE ${target + 1} SUR ${steps.size}"
            titleLabel.text = step.title
            bodyLabel.text = step.body
            prevButton.visibility = if (target == 0) View.INVISIBLE else View.VISIBLE
            val last = target == steps.lastIndex
            nextButton.text = if (last) "Terminer" else "Suivant"
            // Le CTA de fin devient l'action principale ; Terminer reste disponible en secondaire.
            nextButton.background = if (last) softBox(12) else GradientDrawable().apply {
                setColor(LIME)
                cornerRadius = dp(12).toFloat()
            }
            nextButton.setTextColor(if (last) ACCENT_DARK else PANEL)
            finalCta.visibility = if (last) View.VISIBLE else View.GONE
            for (i in 0 until progressRow.childCount) {
                progressRow.getChildAt(i).background = GradientDrawable().apply {
                    setColor(if (i <= target) LIME else LINE)
                    cornerRadius = dp(2).toFloat()
                }
            }
            progressRow.contentDescription = "Progression : étape ${target + 1} sur ${steps.size}"
            contentDescription = "Tutoriel, étape ${target + 1} sur ${steps.size} : ${step.title}"
            bubble.alpha = 0.7f
            // Le nouvel écran doit être mesuré avant de calculer le repère, puis
            // on l'amène dans la zone visible avant de dessiner le spotlight.
            post {
                if (index != target) return@post
                val anchor = anchorOrNull(step.anchor())
                val scroll = feedScroll
                if (anchor != null && scroll != null && anchor.descendsFrom(content)) {
                    // anchor.top est relatif à son parent : on repasse par l'écran
                    // pour obtenir la position réelle dans le contenu défilant.
                    val anchorPos = IntArray(2).also { anchor.getLocationOnScreen(it) }
                    val scrollPos = IntArray(2).also { scroll.getLocationOnScreen(it) }
                    val relativeTop = anchorPos[1] - scrollPos[1] + scroll.scrollY
                    scroll.scrollTo(0, (relativeTop - dp(16)).coerceAtLeast(0))
                }
                post { if (index == target) position() }
            }
        }

        private fun position() {
            val step = steps.getOrNull(index) ?: return
            val w = width
            val h = height
            if (w <= 0 || h <= 0) {
                post { if (!finished) position() }
                return
            }
            val anchor = anchorOrNull(step.anchor())
            val target = if (anchor != null) {
                val loc = IntArray(2)
                anchor.getLocationOnScreen(loc)
                val own = IntArray(2)
                getLocationOnScreen(own)
                val pad = dp(6).toFloat()
                RectF(
                    loc[0] - own[0] - pad,
                    loc[1] - own[1] - pad,
                    loc[0] - own[0] + anchor.width + pad,
                    loc[1] - own[1] + anchor.height + pad
                )
            } else null
            val changed = !rectClose(target, aim)
            aim = target
            if (target == null) {
                holeAnimator?.cancel()
                spotlight.hole = null
            } else if (changed) {
                animateHole(target)
            }
            if (changed || bubble.layoutParams.width <= dp(240)) placeBubble(target)
            if (bubble.alpha < 1f) bubble.animate().alpha(1f).setDuration(160).start()
        }

        private fun placeBubble(target: RectF?) {
            val w = width
            val h = height
            val margin = dp(16)
            val widthPx = minOf(w - margin * 2, dp(460))
            bubble.measure(
                View.MeasureSpec.makeMeasureSpec(widthPx, View.MeasureSpec.EXACTLY),
                View.MeasureSpec.makeMeasureSpec(h, View.MeasureSpec.AT_MOST)
            )
            val bh = bubble.measuredHeight
            val topEdge = insetTop() + dp(10)
            val bottomEdge = (h - insetBottom() - dp(10)).coerceAtLeast(topEdge)
            var top: Int
            if (target == null) {
                top = (h - bh) / 2
            } else {
                val spaceBelow = h - insetBottom() - target.bottom.toInt() - dp(14)
                val spaceAbove = target.top.toInt() - insetTop() - dp(14)
                top = if (spaceBelow >= bh || spaceBelow >= spaceAbove) target.bottom.toInt() + dp(14)
                else target.top.toInt() - dp(14) - bh
            }
            top = top.coerceIn(topEdge, (bottomEdge - bh).coerceAtLeast(topEdge))
            val params = (bubble.layoutParams as? LayoutParams) ?: LayoutParams(widthPx, -2)
            params.width = widthPx
            params.height = -2
            params.leftMargin = (w - widthPx) / 2
            params.topMargin = top
            bubble.layoutParams = params
            bubble.requestLayout()
        }

        private fun animateHole(target: RectF) {
            holeAnimator?.cancel()
            val start = spotlight.hole?.let { RectF(it) }
            if (start == null) {
                spotlight.hole = target
                return
            }
            holeAnimator = ValueAnimator.ofFloat(0f, 1f).apply {
                duration = 220
                interpolator = android.view.animation.DecelerateInterpolator()
                addUpdateListener {
                    val f = it.animatedFraction
                    spotlight.hole = RectF(
                        start.left + (target.left - start.left) * f,
                        start.top + (target.top - start.top) * f,
                        start.right + (target.right - start.right) * f,
                        start.bottom + (target.bottom - start.bottom) * f
                    )
                }
                start()
            }
        }

        private fun rectClose(a: RectF?, b: RectF?): Boolean {
            if (a == null || b == null) return a == null && b == null
            return kotlin.math.abs(a.left - b.left) < 1.5f && kotlin.math.abs(a.top - b.top) < 1.5f &&
                kotlin.math.abs(a.right - b.right) < 1.5f && kotlin.math.abs(a.bottom - b.bottom) < 1.5f
        }

        private fun insetTop(): Int = if (Build.VERSION.SDK_INT >= 30) {
            rootWindowInsets?.getInsets(WindowInsets.Type.systemBars())?.top ?: 0
        } else dp(24)

        private fun insetBottom(): Int = if (Build.VERSION.SDK_INT >= 30) {
            rootWindowInsets?.getInsets(WindowInsets.Type.systemBars())?.bottom ?: 0
        } else dp(16)

        private inner class SpotlightView : View(this@MainActivity) {
            var hole: RectF? = null
                set(value) {
                    field = value
                    invalidate()
                }
            private val scrimPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.argb(200, 7, 10, 20) }
            private val glowPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE }
            private val ringPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE }
            private val scrimPath = Path()
            private val holePath = Path()

            override fun onDraw(canvas: Canvas) {
                val w = width.toFloat()
                val h = height.toFloat()
                if (w <= 0f || h <= 0f) return
                val radius = dp(18).toFloat()
                val target = hole
                if (target == null || target.isEmpty) {
                    canvas.drawRect(0f, 0f, w, h, scrimPaint)
                    return
                }
                scrimPath.reset()
                scrimPath.addRect(0f, 0f, w, h, Path.Direction.CW)
                holePath.reset()
                holePath.addRoundRect(target, radius, radius, Path.Direction.CW)
                scrimPath.op(holePath, Path.Op.DIFFERENCE)
                canvas.drawPath(scrimPath, scrimPaint)
                glowPaint.color = Color.argb(46, Color.red(LIME), Color.green(LIME), Color.blue(LIME))
                glowPaint.strokeWidth = dp(9).toFloat()
                canvas.drawRoundRect(target, radius, radius, glowPaint)
                ringPaint.color = LIME
                ringPaint.strokeWidth = dp(2).toFloat()
                canvas.drawRoundRect(target, radius, radius, ringPaint)
            }
        }
    }

    /** Icônes de navigation dessinées localement, dans le style filaire du site. */
    private inner class NavIconView(context: Context, private val route: String) : View(context) {
        var iconColor: Int = MUTED
            set(value) { field = value; invalidate() }

        private val stroke = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.STROKE
            strokeCap = Paint.Cap.ROUND
            strokeJoin = Paint.Join.ROUND
        }

        override fun onDraw(canvas: Canvas) {
            super.onDraw(canvas)
            val side = minOf(width, height).toFloat()
            if (side <= 0f) return
            canvas.save()
            canvas.scale(side / 24f, side / 24f)
            stroke.color = iconColor
            stroke.strokeWidth = 1.8f
            when (route) {
                "home" -> {
                    val box = RectF()
                    listOf(3f to 3f, 14f to 3f, 14f to 14f, 3f to 14f).forEach { (x, y) ->
                        box.set(x, y, x + 7f, y + 7f)
                        canvas.drawRoundRect(box, 2f, 2f, stroke)
                    }
                }
                "tracking" -> {
                    val path = Path().apply {
                        moveTo(4f, 19f); lineTo(4f, 5f)
                        moveTo(4f, 19f); lineTo(20f, 19f)
                        moveTo(8f, 15f); lineTo(11f, 11f); lineTo(14f, 13f); lineTo(19f, 6f)
                    }
                    canvas.drawPath(path, stroke)
                }
                "coupon" -> {
                    val path = Path().apply {
                        moveTo(5f, 4f); lineTo(19f, 4f); lineTo(19f, 20f); lineTo(5f, 20f); close()
                        moveTo(5f, 7f); lineTo(19f, 7f)
                        moveTo(9f, 11f); lineTo(16f, 11f)
                        moveTo(9f, 15f); lineTo(15f, 15f)
                    }
                    canvas.drawPath(path, stroke)
                }
                "analysis" -> {
                    canvas.drawCircle(10.5f, 10.5f, 6.2f, stroke)
                    canvas.drawLine(15.2f, 15.2f, 20.5f, 20.5f, stroke)
                    val path = Path().apply {
                        moveTo(7.6f, 12.4f); lineTo(9.6f, 10.2f); lineTo(11.5f, 11.4f); lineTo(13.6f, 8.2f)
                    }
                    canvas.drawPath(path, stroke)
                }
                "notifications" -> {
                    val path = Path().apply {
                        moveTo(18f, 8f)
                        cubicTo(18f, 4.7f, 15.3f, 2f, 12f, 2f)
                        cubicTo(8.7f, 2f, 6f, 4.7f, 6f, 8f)
                        cubicTo(6f, 15f, 3f, 15f, 3f, 17f)
                        lineTo(21f, 17f)
                        cubicTo(21f, 15f, 18f, 15f, 18f, 8f)
                        moveTo(10f, 21f); lineTo(14f, 21f)
                    }
                    canvas.drawPath(path, stroke)
                }
                "subscription" -> {
                    canvas.drawRoundRect(3f, 5f, 21f, 19f, 2.5f, 2.5f, stroke)
                    canvas.drawLine(3f, 9f, 21f, 9f, stroke)
                    canvas.drawLine(6.5f, 14.5f, 11f, 14.5f, stroke)
                }
                "profile" -> {
                    canvas.drawCircle(12f, 8f, 3.8f, stroke)
                    val path = Path().apply {
                        moveTo(4.5f, 21f)
                        cubicTo(4.5f, 15.5f, 8.5f, 13.5f, 12f, 13.5f)
                        cubicTo(15.5f, 13.5f, 19.5f, 15.5f, 19.5f, 21f)
                    }
                    canvas.drawPath(path, stroke)
                }
                "oracle" -> {
                    // Orbe et orbite inclinée, satellite plein.
                    canvas.drawCircle(12f, 12f, 3.2f, stroke)
                    canvas.save()
                    canvas.rotate(-20f, 12f, 12f)
                    canvas.drawOval(RectF(2.5f, 7.8f, 21.5f, 16.2f), stroke)
                    canvas.restore()
                    val dot = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL; color = iconColor }
                    canvas.drawCircle(19.4f, 8.6f, 1.7f, dot)
                }
                "nexus" -> {
                    // Prisme : triangle de verre et deux rais réfractés.
                    val prism = Path().apply {
                        moveTo(12f, 4.2f)
                        lineTo(20.2f, 18.4f)
                        lineTo(3.8f, 18.4f)
                        close()
                    }
                    canvas.drawPath(prism, stroke)
                    canvas.drawLine(7.4f, 15.6f, 12f, 9.2f, stroke)
                    canvas.drawLine(12f, 9.2f, 16.6f, 15.6f, stroke)
                    val ray = Paint(Paint.ANTI_ALIAS_FLAG).apply {
                        style = Paint.Style.STROKE
                        strokeWidth = 1.2f
                        strokeCap = Paint.Cap.ROUND
                        color = iconColor
                        alpha = 150
                    }
                    canvas.drawLine(1.5f, 21.5f, 6.4f, 16.6f, ray)
                    canvas.drawLine(17.6f, 16.6f, 22.5f, 21.5f, ray)
                }
            }
            canvas.restore()
        }
    }
}

internal data class ApiResult(
    val ok: Boolean,
    val status: Int,
    val body: String,
    val error: String? = null,
    val location: String? = null,
) {
    fun jsonOrNull(): JSONObject? = runCatching { JSONObject(body) }.getOrNull()
    fun errorMessage(fallback: String): String = jsonOrNull()?.optString("error")?.takeIf { it.isNotBlank() && it != "null" } ?: error ?: fallback
}

/** Rangée de puces qui passe à la ligne quand la largeur manque, sans
 *  dépendance externe. Les enfants doivent porter des MarginLayoutParams. */
private class FlowRow(context: Context) : ViewGroup(context) {
    override fun generateDefaultLayoutParams(): LayoutParams =
        MarginLayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT)

    override fun generateLayoutParams(attrs: android.util.AttributeSet?): LayoutParams =
        MarginLayoutParams(context, attrs)

    override fun checkLayoutParams(p: LayoutParams?): Boolean = p is MarginLayoutParams

    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
        val width = MeasureSpec.getSize(widthMeasureSpec)
        val available = (width - paddingLeft - paddingRight).coerceAtLeast(0)
        var lineWidth = 0
        var lineHeight = 0
        var total = 0
        for (i in 0 until childCount) {
            val child = getChildAt(i)
            if (child.visibility == GONE) continue
            measureChild(child, MeasureSpec.makeMeasureSpec(available, MeasureSpec.AT_MOST), heightMeasureSpec)
            val lp = child.layoutParams as MarginLayoutParams
            val w = child.measuredWidth + lp.leftMargin + lp.rightMargin
            val h = child.measuredHeight + lp.topMargin + lp.bottomMargin
            if (lineWidth > 0 && lineWidth + w > available) {
                total += lineHeight
                lineWidth = 0
                lineHeight = 0
            }
            lineWidth += w
            lineHeight = maxOf(lineHeight, h)
        }
        total += lineHeight
        setMeasuredDimension(width, total + paddingTop + paddingBottom)
    }

    override fun onLayout(changed: Boolean, l: Int, t: Int, r: Int, b: Int) {
        val available = (width - paddingLeft - paddingRight).coerceAtLeast(0)
        var x = paddingLeft
        var y = paddingTop
        var lineHeight = 0
        for (i in 0 until childCount) {
            val child = getChildAt(i)
            if (child.visibility == GONE) continue
            val lp = child.layoutParams as MarginLayoutParams
            val w = child.measuredWidth + lp.leftMargin + lp.rightMargin
            val h = child.measuredHeight + lp.topMargin + lp.bottomMargin
            if (x > paddingLeft && x - paddingLeft + w > available) {
                x = paddingLeft
                y += lineHeight
                lineHeight = 0
            }
            child.layout(x + lp.leftMargin, y + lp.topMargin, x + lp.leftMargin + child.measuredWidth, y + lp.topMargin + child.measuredHeight)
            x += w
            lineHeight = maxOf(lineHeight, h)
        }
    }
}

/**
 * Jeton d'annulation partagé entre l'écran et la requête HTTP en cours :
 * annuler déconnecte la connexion bloquée, ce qui libère le thread aussitôt.
 */
/** ScrollView qui actualise quand on tire son contenu vers le bas.
 *  Écrit à la main plutôt que via SwipeRefreshLayout pour ne pas ajouter
 *  de dépendance à l'APK. */
private class PullRefreshScrollView(context: Context) : ScrollView(context) {
    var onPull: ((Float) -> Unit)? = null
    var onRefresh: (() -> Unit)? = null
    /** Le geste n'a de sens que sur l'écran qui sait quoi recharger. */
    var pullEnabled = false
    private val slop = ViewConfiguration.get(context).scaledTouchSlop.toFloat()
    private var startY = 0f
    private var armed = false
    private var pulling = false
    private var distance = 0f
    private val maxPull: Float get() = resources.displayMetrics.density * 96f

    override fun onInterceptTouchEvent(ev: MotionEvent): Boolean =
        track(ev) || super.onInterceptTouchEvent(ev)

    override fun onTouchEvent(ev: MotionEvent): Boolean =
        track(ev) || super.onTouchEvent(ev)

    /** Suit le geste dans les deux chemins de distribution : quand aucun enfant
     *  n'a pris le DOWN, ScrollView ne rappelle plus onInterceptTouchEvent et
     *  les MOVE arrivent directement ici. */
    private fun track(ev: MotionEvent): Boolean {
        when (ev.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                startY = ev.y
                armed = pullEnabled && !canScrollVertically(-1)
                pulling = false
            }
            MotionEvent.ACTION_MOVE -> {
                if (!pulling) {
                    if (!armed || ev.y - startY <= slop) return false
                    pulling = true
                    startY = ev.y
                    distance = 0f
                    // Un tirage interrompt l'inertie d'un défilement qui se termine.
                    fling(0)
                }
                // Le contenu suit le doigt 1:1 pour que le geste réponde au
                // premier centimètre, pas au tiers de l'écran.
                distance = (ev.y - startY).coerceIn(0f, maxPull)
                getChildAt(0)?.translationY = distance
                onPull?.invoke((distance / maxPull).coerceIn(0f, 1f))
                return true
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                if (!pulling) {
                    armed = false
                    return false
                }
                pulling = false
                armed = false
                val trigger = distance >= maxPull * PULL_TRIGGER_FRACTION
                getChildAt(0)?.animate()?.translationY(0f)?.setDuration(170)?.start()
                distance = 0f
                onPull?.invoke(0f)
                if (trigger) onRefresh?.invoke()
                return true
            }
        }
        return false
    }
}

internal class CancelToken {
    @Volatile var cancelled = false
        private set
    private val connections = java.util.concurrent.ConcurrentHashMap.newKeySet<HttpURLConnection>()

    fun track(connection: HttpURLConnection) {
        connections.add(connection)
        if (cancelled) runCatching { connection.disconnect() }
    }

    fun untrack(connection: HttpURLConnection) { connections.remove(connection) }

    fun cancel() {
        cancelled = true
        // KeySetView.clear() exige Android 7.0 ; remove() fonctionne depuis
        // le niveau d’API minimal de l’application.
        connections.toList().forEach { connection ->
            runCatching { connection.disconnect() }
            connections.remove(connection)
        }
    }
}

internal class ApiClient(private val cookies: CookieManager, private val deviceId: String = "") {
    private val cancelToken = ThreadLocal<CancelToken?>()

    /** Exécute une tâche réseau avec un jeton partagé, pour pouvoir l'annuler. */
    fun <T> withCancellation(token: CancelToken?, block: () -> T): T {
        val previous = cancelToken.get()
        cancelToken.set(token)
        return try {
            block()
        } finally {
            if (previous == null) cancelToken.remove() else cancelToken.set(previous)
        }
    }
    private companion object {
        const val CONNECT_TIMEOUT_MS = 20_000
        const val READ_TIMEOUT_MS = 30_000
        const val LONG_READ_TIMEOUT_MS = 140_000
        const val MAX_ATTEMPTS = 2
        const val RETRY_DELAY_MS = 300L
    }

    fun get(path: String): ApiResult = execute("GET", path, null)
    fun post(path: String, json: JSONObject): ApiResult = execute("POST", path, json.toString().toByteArray(StandardCharsets.UTF_8), "application/json")
    fun patch(path: String, json: JSONObject): ApiResult = execute("PATCH", path, json.toString().toByteArray(StandardCharsets.UTF_8), "application/json")
    fun delete(path: String): ApiResult = execute("DELETE", path, null)
    fun postForm(path: String, values: Map<String, String>): ApiResult {
        val body = values.entries.joinToString("&") { "${encode(it.key)}=${encode(it.value)}" }.toByteArray(StandardCharsets.UTF_8)
        return execute("POST", path, body, "application/x-www-form-urlencoded")
    }
    fun postMultipart(path: String, values: Map<String, String>, fileField: String, filename: String, mime: String, file: ByteArray): ApiResult {
        val boundary = "oracxpred-${System.nanoTime()}"
        val output = ByteArrayOutputStream()
        values.forEach { (name, value) ->
            output.write("--$boundary\r\nContent-Disposition: form-data; name=\"$name\"\r\n\r\n$value\r\n".toByteArray(StandardCharsets.UTF_8))
        }
        output.write("--$boundary\r\nContent-Disposition: form-data; name=\"$fileField\"; filename=\"${filename.replace("\"", "")}".toByteArray(StandardCharsets.UTF_8))
        output.write("\"\r\nContent-Type: $mime\r\n\r\n".toByteArray(StandardCharsets.UTF_8))
        output.write(file)
        output.write("\r\n--$boundary--\r\n".toByteArray(StandardCharsets.UTF_8))
        return execute("POST", path, output.toByteArray(), "multipart/form-data; boundary=$boundary")
    }

    fun login(username: String, password: String): ApiResult {
        val form = "username=${encode(username)}&password=${encode(password)}".toByteArray(StandardCharsets.UTF_8)
        val result = execute("POST", "/login", form, "application/x-www-form-urlencoded", followRedirects = false)
        if (result.status in 200..399) {
            val verification = get("/api/tracking/data?limit=1")
            if (verification.jsonOrNull()?.optBoolean("success") == true) {
                return ApiResult(true, result.status, "{}", location = result.location)
            }
        }
        return ApiResult(false, result.status, result.body, result.error ?: "Connexion refusée. Vérifiez vos identifiants.")
    }

    fun register(username: String, email: String, password: String): ApiResult {
        val form = "username=${encode(username)}&email=${encode(email)}&password=${encode(password)}&confirm_password=${encode(password)}"
            .toByteArray(StandardCharsets.UTF_8)
        val result = execute("POST", "/register", form, "application/x-www-form-urlencoded", followRedirects = false)
        val bouncedBack = result.location?.contains("/register") == true
        return if (result.ok || (result.status in 300..399 && !bouncedBack)) {
            ApiResult(true, result.status, "{}", location = result.location)
        } else {
            ApiResult(
                false,
                result.status,
                result.body,
                result.error ?: "Le nom d’utilisateur ou l’adresse e-mail existe déjà, ou les champs sont invalides."
            )
        }
    }

    private fun execute(
        method: String,
        path: String,
        body: ByteArray?,
        contentType: String? = null,
        followRedirects: Boolean = true
    ): ApiResult {
        val attempts = if (method == "GET") MAX_ATTEMPTS else 1
        val token = cancelToken.get()
        var last = ApiResult(false, 0, "", "Impossible de joindre le serveur.")
        for (attempt in 1..attempts) {
            last = executeOnce(method, path, body, contentType, followRedirects)
            // Une annulation ne doit jamais être relancée par la nouvelle tentative.
            if (token?.cancelled == true) return ApiResult(false, 0, "", "Chargement annulé.")
            // Network failures and 5xx are retried; any 4xx is a definitive answer.
            if (last.status != 0 && last.status < 500) return last
            if (attempt < attempts) runCatching { Thread.sleep(RETRY_DELAY_MS * attempt) }
        }
        return last
    }

    private fun executeOnce(
        method: String,
        path: String,
        body: ByteArray?,
        contentType: String?,
        followRedirects: Boolean
    ): ApiResult {
        val url = URL(SERVER_ORIGIN.trimEnd('/') + path)
        val connection = (url.openConnection() as HttpURLConnection).apply {
            requestMethod = method
            connectTimeout = CONNECT_TIMEOUT_MS
            readTimeout = if (
                path == "/api/coupon/generate" ||
                path.contains("/bookmaker-code") ||
                path.startsWith("/match/")
            ) {
                LONG_READ_TIMEOUT_MS
            } else {
                READ_TIMEOUT_MS
            }
            instanceFollowRedirects = followRedirects
            useCaches = false
            setRequestProperty("Accept", "application/json")
            setRequestProperty("Accept-Language", "fr")
            setRequestProperty("User-Agent", "ORACXPRED-Android/1.0")
            if (deviceId.isNotBlank()) setRequestProperty("X-Device-Id", deviceId)
            if (contentType != null) setRequestProperty("Content-Type", contentType)
            if (body != null) doOutput = true
        }
        val token = cancelToken.get()
        token?.track(connection)
        return try {
            if (body != null) connection.outputStream.use { it.write(body) }
            val code = connection.responseCode
            val stream = if (code >= 400) connection.errorStream else connection.inputStream
            val response = stream?.use { input ->
                val out = ByteArrayOutputStream()
                input.copyTo(out)
                out.toString("UTF-8")
            }.orEmpty()
            ApiResult(code in 200..299, code, response, location = connection.getHeaderField("Location"))
        } catch (e: Exception) {
            if (token?.cancelled == true) ApiResult(false, 0, "", "Chargement annulé.")
            else ApiResult(false, 0, "", networkMessage(e))
        } finally {
            token?.untrack(connection)
            connection.disconnect()
        }
    }

    private fun networkMessage(error: Throwable): String = when (error) {
        is UnknownHostException -> "Serveur introuvable. Vérifiez votre connexion Internet."
        is SocketTimeoutException -> "Le serveur met trop de temps à répondre. Réessayez."
        is SSLException -> "Connexion sécurisée impossible. Vérifiez la date et l’heure de l’appareil."
        is ConnectException -> "Connexion au serveur impossible. Réessayez dans un instant."
        else -> error.message?.takeIf { it.isNotBlank() } ?: "Impossible de joindre le serveur."
    }

    private fun encode(value: String): String = URLEncoder.encode(value, "UTF-8")
}

internal class CookieVault(context: Context) {
    private val prefs = context.getSharedPreferences("secure_login", Context.MODE_PRIVATE)
    private val keyAlias = "oracxpred_cookie_key"

    fun save(manager: CookieManager, origin: URL) {
        val value = manager.cookieStore.get(origin.toURI())
            .filter { it.name == "persistent_session_token" || it.name == "session" }
            .joinToString("\n") { it.toString() }
        if (value.isBlank()) return
        runCatching {
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.ENCRYPT_MODE, key())
            val encrypted = cipher.doFinal(value.toByteArray(StandardCharsets.UTF_8))
            val packed = cipher.iv + encrypted
            prefs.edit().putString("cookies", Base64.encodeToString(packed, Base64.NO_WRAP)).apply()
        }
    }

    fun restore(manager: CookieManager, origin: URL) {
        val packed = runCatching { Base64.decode(prefs.getString("cookies", null), Base64.NO_WRAP) }.getOrNull() ?: return
        runCatching {
            val iv = packed.copyOfRange(0, 12)
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, iv))
            val clear = cipher.doFinal(packed.copyOfRange(12, packed.size)).toString(StandardCharsets.UTF_8)
            clear.split('\n').filter(String::isNotBlank).forEach { cookie ->
                runCatching { HttpCookie.parse(cookie).firstOrNull()?.let { manager.cookieStore.add(origin.toURI(), it) } }
            }
        }.onFailure { prefs.edit().remove("cookies").apply() }
    }

    private fun key(): SecretKey {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (store.getKey(keyAlias, null) as? SecretKey)?.let { return it }
        val generator = KeyGenerator.getInstance("AES", "AndroidKeyStore")
        generator.init(android.security.keystore.KeyGenParameterSpec.Builder(
            keyAlias,
            android.security.keystore.KeyProperties.PURPOSE_ENCRYPT or android.security.keystore.KeyProperties.PURPOSE_DECRYPT
        ).setBlockModes(android.security.keystore.KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(android.security.keystore.KeyProperties.ENCRYPTION_PADDING_NONE)
            .setRandomizedEncryptionRequired(true)
            .build())
        return generator.generateKey()
    }
}
