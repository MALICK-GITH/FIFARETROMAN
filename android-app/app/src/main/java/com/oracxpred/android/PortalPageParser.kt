package com.oracxpred.android

import org.jsoup.Jsoup
import org.jsoup.nodes.Element

internal data class PortalField(
    val name: String,
    val label: String,
    val type: String,
    val value: String,
    val options: List<Pair<String, String>> = emptyList(),
    val required: Boolean = false,
    val checked: Boolean = false,
)

internal data class PortalButton(val label: String, val name: String, val value: String)
internal data class PortalForm(
    val action: String,
    val method: String,
    val fields: List<PortalField>,
    val buttons: List<PortalButton>,
)
internal data class PortalLink(val label: String, val path: String)
internal data class PortalPage(
    val title: String,
    val summary: String,
    val sections: List<String>,
    val rows: List<List<String>>,
    val forms: List<PortalForm>,
    val links: List<PortalLink>,
)

/** Parse server-rendered pages into native labels, tables, links, and editable forms. */
internal object PortalPageParser {
    fun parse(html: String, currentPath: String): PortalPage {
        val doc = Jsoup.parse(html)
        doc.select("script,style,svg,iframe,canvas,nav").remove()
        val title = doc.selectFirst("main h1, main h2, h1, h2, title")?.text()?.takeIf(String::isNotBlank)
            ?: currentPath.trim('/').ifBlank { "ORACXPRED" }
        val summary = doc.select("main p, .hero p, .subtitle, header p")
            .map { it.text().trim() }.filter(String::isNotBlank).distinct().take(4).joinToString("\n")
        val sections = doc.select("main h2, main h3, main .stat-card, main .stat, main .panel-head")
            .map { it.text().trim() }.filter(String::isNotBlank).distinct().take(40)
        val rows = doc.select("main table tr, body table tr").map { row ->
            row.select("th,td").map { it.text().trim() }.filter(String::isNotBlank)
        }.filter { it.isNotEmpty() }.take(100)
        val links = doc.select("a[href]").mapNotNull { anchor ->
            val target = anchor.attr("href").trim()
            val path = when {
                target.startsWith("/") && !target.startsWith("//") -> target.substringBefore('#')
                target.startsWith("#") -> currentPath.substringBefore('#') + target
                target.startsWith("https://", ignoreCase = true) -> target
                else -> ""
            }
            if (path.isBlank()) null else PortalLink(anchor.text().trim().ifBlank { "Ouvrir" }, path)
        }.distinctBy { it.path }.take(80)
        val forms = doc.select("form").mapNotNull { form -> parseForm(form, currentPath) }.take(80)
        return PortalPage(title, summary, sections, rows, forms, links)
    }

    private fun parseForm(form: Element, currentPath: String): PortalForm? {
        val action = form.attr("action").trim().ifBlank { currentPath }
        val method = form.attr("method").trim().ifBlank { "GET" }.uppercase()
        val fields = ArrayList<PortalField>()
        form.select("input[name],select[name],textarea[name]").forEach { element ->
            val name = element.attr("name").trim()
            if (name.isBlank()) return@forEach
            val type = if (element.tagName() == "select") "select" else if (element.tagName() == "textarea") "textarea" else element.attr("type").ifBlank { "text" }.lowercase()
            if (type in setOf("submit", "button", "image", "reset")) return@forEach
            val label = element.attr("aria-label").ifBlank {
                element.attr("placeholder").ifBlank {
                    element.parent()?.selectFirst("label")?.text()?.ifBlank { name } ?: name
                }
            }
            val options = if (type == "select") element.select("option").map { it.attr("value") to it.text().trim() } else emptyList()
            val value = when {
                type == "textarea" -> element.text()
                type == "select" -> element.selectFirst("option[selected]")?.attr("value") ?: options.firstOrNull()?.first.orEmpty()
                else -> element.attr("value")
            }
            fields.add(PortalField(name, label, type, value, options, element.hasAttr("required"), element.hasAttr("checked")))
        }
        val buttons = form.select("button, input[type=submit], input[type=button]").map { button ->
            val label = button.text().trim().ifBlank { button.attr("value").ifBlank { "Envoyer" } }
            PortalButton(label, button.attr("name"), button.attr("value"))
        }.ifEmpty { listOf(PortalButton("Envoyer", "", "")) }
        if (fields.isEmpty() && buttons.isEmpty()) return null
        return PortalForm(action, method, fields, buttons)
    }
}
