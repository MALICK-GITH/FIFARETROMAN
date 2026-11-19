package com.oracxpred.android

import android.content.Context
import android.graphics.Rect
import android.view.View
import android.widget.ImageView
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsFocusedAsState
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicText
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.positionInRoot
import androidx.compose.ui.platform.AbstractComposeView
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.ViewCompositionStrategy
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView

/** Présentation uniquement : les statuts, scores, cotes et actions viennent de
 * MainActivity. Ce composant n'effectue aucune requête ni prédiction. */
internal data class RealFeedFixture(
    val key: String,
    val home: String,
    val away: String,
    val league: String,
    val kickoff: String,
    val status: String,
    val score: String,
    val homeLogo: String,
    val awayLogo: String,
    val odds: List<String>,
)

internal data class RealFeedPresentation(
    val fixtures: List<RealFeedFixture> = emptyList(),
    val total: Int = 0,
    val selectedStatus: Int = 0,
    val statusCounts: List<Int> = listOf(0, 0, 0, 0),
    val refreshing: Boolean = false,
    val filtersActive: Boolean = false,
    val sourceEmpty: Boolean = true,
)

internal data class RealFeedColors(
    val panel: Int,
    val field: Int,
    val text: Int,
    val muted: Int,
    val border: Int,
    val accent: Int,
    val accentInk: Int,
    val live: Int,
    val liveBackground: Int,
)

/** Column paginée dans le ScrollView existant : un seul défilement vertical,
 * le geste d'actualisation et le préchargement natifs restent responsables. */
internal class RealFeedComposeView(
    context: Context,
    private val colors: RealFeedColors,
    private val createFilterButton: () -> View,
    private val createLogo: (String, String, Int) -> ImageView,
    private val onStatus: (Int) -> Unit,
    private val onRefresh: () -> Unit,
    private val onResetFilters: () -> Unit,
    private val onAnalyze: (String) -> Unit,
    private val onDetails: (String) -> Unit,
    private val onLoadMore: () -> Unit,
    private val onFirstCardBounds: (Rect) -> Unit,
) : AbstractComposeView(context) {
    private var presentation by mutableStateOf(RealFeedPresentation())

    init {
        // Une navigation retire cette vue : sa composition doit disparaître
        // immédiatement, pas attendre la destruction de l'activité.
        setViewCompositionStrategy(ViewCompositionStrategy.DisposeOnDetachedFromWindowOrReleasedFromPool)
    }

    fun submit(value: RealFeedPresentation) { presentation = value }
    fun setRefreshing(value: Boolean) { presentation = presentation.copy(refreshing = value) }

    @Composable
    override fun Content() {
        val feed = presentation
        Column(Modifier.fillMaxWidth().padding(bottom = 24.dp)) {
            StatusSelector(feed)
            Spacer(Modifier.height(12.dp))
            // Réutilise aussi le repère natif du tutoriel et son badge de filtres.
            AndroidView(factory = { createFilterButton() }, modifier = Modifier.fillMaxWidth())
            Spacer(Modifier.height(8.dp))
            Control(
                if (feed.refreshing) "Actualisation…" else "Actualiser les matchs",
                Modifier.fillMaxWidth(), enabled = !feed.refreshing, onClick = onRefresh,
            )
            Spacer(Modifier.height(24.dp))
            Copy(
                "${feed.total} ${if (feed.total == 1) "rencontre" else "rencontres"}",
                18, Color(colors.text), FontWeight.Bold,
                Modifier.semantics { heading() },
            )
            Spacer(Modifier.height(12.dp))
            if (feed.fixtures.isEmpty()) {
                Copy(
                    if (feed.sourceEmpty) "Le flux ne contient aucun match pour le moment."
                    else "Aucun match ne correspond aux filtres sélectionnés.",
                    16, Color(colors.muted),
                )
                Spacer(Modifier.height(12.dp))
                if (feed.filtersActive) Control(
                    "Réinitialiser les filtres", Modifier.fillMaxWidth(), onClick = onResetFilters,
                )
            } else {
                feed.fixtures.forEachIndexed { index, fixture ->
                    key(fixture.key) {
                        val anchor = if (index == 0) Modifier.onGloballyPositioned { coordinates ->
                            val position = coordinates.positionInRoot()
                            onFirstCardBounds(Rect(
                                position.x.toInt(), position.y.toInt(),
                                position.x.toInt() + coordinates.size.width,
                                position.y.toInt() + coordinates.size.height,
                            ))
                        } else Modifier
                        Scoreboard(fixture, anchor)
                        Spacer(Modifier.height(16.dp))
                    }
                }
                if (feed.fixtures.size < feed.total) {
                    Control("Afficher plus de matchs", Modifier.fillMaxWidth(), onClick = onLoadMore)
                }
            }
        }
    }

    @Composable
    private fun StatusSelector(feed: RealFeedPresentation) {
        val labels = listOf("Tous", "En direct", "À venir", "Terminés")
        val fontScale = LocalDensity.current.fontScale
        BoxWithConstraints(Modifier.fillMaxWidth()) {
            val columns = if (maxWidth < 360.dp || fontScale > 1.3f) 2 else 4
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                labels.indices.toList().chunked(columns).forEach { group ->
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        group.forEach { index ->
                            Control(
                                "${labels[index]} (${feed.statusCounts.getOrElse(index) { 0 }})",
                                Modifier.weight(1f),
                                active = feed.selectedStatus == index,
                                tab = true,
                                onClick = { onStatus(index) },
                            )
                        }
                    }
                }
            }
        }
    }

    @Composable
    private fun Scoreboard(fixture: RealFeedFixture, modifier: Modifier) {
        val shape = RoundedCornerShape(18.dp)
        val live = fixture.status == "En direct"
        val scoreParts = fixture.score.split(" : ").takeIf { it.size == 2 }
        val interaction = remember { MutableInteractionSource() }
        val focused by interaction.collectIsFocusedAsState()
        val pressed by interaction.collectIsPressedAsState()
        Column(
            modifier.fillMaxWidth().clip(shape)
                .background(Color(if (pressed) colors.field else colors.panel))
                .border(if (focused) 2.dp else 1.dp, Color(if (focused) colors.accent else colors.border), shape)
                .clickable(interactionSource = interaction, indication = null, role = Role.Button,
                    onClickLabel = "Ouvrir les détails de ${fixture.home} contre ${fixture.away}") {
                    onDetails(fixture.key)
                }
                .padding(16.dp),
        ) {
            Copy(fixture.league, 13, Color(colors.muted), FontWeight.Medium)
            Spacer(Modifier.height(8.dp))
            // Pas de minute ou de score extrapolé à partir de l'heure du match.
            Copy(
                "${fixture.status} · ${fixture.kickoff}", 13,
                Color(if (live) colors.live else colors.muted), FontWeight.Medium,
                Modifier.fillMaxWidth().background(
                    Color(if (live) colors.liveBackground else colors.field), RoundedCornerShape(8.dp),
                ).padding(horizontal = 10.dp, vertical = 8.dp),
            )
            Spacer(Modifier.height(16.dp))
            Team(fixture.home, fixture.homeLogo, scoreParts?.get(0).orEmpty())
            Spacer(Modifier.height(12.dp))
            Team(fixture.away, fixture.awayLogo, scoreParts?.get(1).orEmpty())
            Spacer(Modifier.height(16.dp))
            if (fixture.odds.any { it != "—" }) {
                Row(Modifier.fillMaxWidth()) {
                    listOf("1 · Domicile", "X · Nul", "2 · Extérieur").forEachIndexed { index, label ->
                        Column(Modifier.weight(1f).padding(horizontal = 3.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                            Copy(label, 12, Color(colors.muted), align = TextAlign.Center)
                            Spacer(Modifier.height(4.dp))
                            Copy(fixture.odds.getOrElse(index) { "—" }, 17, Color(colors.text), FontWeight.Bold,
                                family = FontFamily.Monospace, align = TextAlign.Center)
                        }
                    }
                }
                Spacer(Modifier.height(16.dp))
            } else {
                Copy("Cotes 1X2 indisponibles", 13, Color(colors.muted))
                Spacer(Modifier.height(12.dp))
            }
            // Action principale pleine largeur : les grands noms et la police
            // agrandie ne sont plus en concurrence avec un deuxième bouton.
            Control("Analyser ce match", Modifier.fillMaxWidth(), primary = true) { onAnalyze(fixture.key) }
            Spacer(Modifier.height(8.dp))
            Control("Détails du match", Modifier.fillMaxWidth()) { onDetails(fixture.key) }
        }
    }

    @Composable
    private fun Team(name: String, logo: String, score: String) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            key(logo, name) {
                AndroidView(factory = { createLogo(logo, name, 32) }, modifier = Modifier.size(32.dp))
            }
            Spacer(Modifier.width(12.dp))
            Copy(name, 17, Color(colors.text), FontWeight.SemiBold, Modifier.weight(1f))
            if (score.isNotBlank()) {
                Spacer(Modifier.width(12.dp))
                Copy(score, 30, Color(colors.accent), FontWeight.Bold,
                    family = FontFamily.Monospace, align = TextAlign.End)
            }
        }
    }

    @Composable
    private fun Control(
        text: String,
        modifier: Modifier = Modifier,
        enabled: Boolean = true,
        active: Boolean = false,
        primary: Boolean = false,
        tab: Boolean = false,
        onClick: () -> Unit,
    ) {
        val interaction = remember { MutableInteractionSource() }
        val focused by interaction.collectIsFocusedAsState()
        val pressed by interaction.collectIsPressedAsState()
        val filled = primary || active
        val background = when {
            filled -> Color(colors.accent)
            pressed -> Color(colors.panel)
            else -> Color(colors.field)
        }
        val foreground = Color(when {
            filled -> colors.accentInk
            !enabled -> colors.muted
            else -> colors.text
        })
        val shape = RoundedCornerShape(12.dp)
        Box(
            modifier.heightIn(min = 52.dp).clip(shape).background(background)
                .border(if (focused) 2.dp else 1.dp,
                    Color(if (focused || active) colors.accent else colors.border), shape)
                .semantics {
                    contentDescription = text
                    if (tab) selected = active
                }
                .clickable(enabled = enabled, interactionSource = interaction, indication = null,
                    role = if (tab) Role.Tab else Role.Button, onClick = onClick)
                .padding(horizontal = 12.dp, vertical = 12.dp),
            contentAlignment = Alignment.Center,
        ) {
            Copy(text, 14, foreground, if (filled) FontWeight.Bold else FontWeight.Medium,
                align = TextAlign.Center)
        }
    }

    @Composable
    private fun Copy(
        text: String,
        size: Int,
        color: Color,
        weight: FontWeight = FontWeight.Normal,
        modifier: Modifier = Modifier,
        family: FontFamily = FontFamily.SansSerif,
        align: TextAlign = TextAlign.Start,
    ) {
        BasicText(text, modifier = modifier, style = TextStyle(
            color = color, fontSize = size.sp, lineHeight = (size * 1.3f).sp,
            fontWeight = weight, fontFamily = family, textAlign = align,
        ))
    }
}
