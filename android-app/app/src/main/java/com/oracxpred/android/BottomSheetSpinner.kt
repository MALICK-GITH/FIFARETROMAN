package com.oracxpred.android

import android.app.Dialog
import android.content.Context
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.ColorDrawable
import android.graphics.drawable.GradientDrawable
import android.os.Build
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.view.accessibility.AccessibilityEvent
import android.widget.ArrayAdapter
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.Spinner
import android.widget.TextView
import kotlin.math.min

/**
 * Même API qu’un Spinner, mais le choix s’ouvre dans une bottom sheet lisible,
 * avec des lignes de 52 dp et des descriptions TalkBack explicites.
 */
internal class BottomSheetSpinner(
    context: Context,
    items: List<String>,
    private val sheetTitle: String = "Choisir une option"
) : Spinner(context) {
    private var options = items.toList()

    init {
        adapter = ArrayAdapter(context, android.R.layout.simple_spinner_dropdown_item, options)
        isClickable = true
        isFocusable = true
        contentDescription = sheetTitle
    }

    /**
     * Remplace la liste sans recréer la vue (le coupon change de monde).
     * La sélection courante est conservée si elle existe encore, sinon la
     * première option prend sa place.
     */
    fun setOptions(newOptions: List<String>, preferred: String? = null) {
        val current = preferred ?: selectedItem?.toString()
        options = newOptions.toList()
        adapter = ArrayAdapter(context, android.R.layout.simple_spinner_dropdown_item, options)
        val index = current?.let { options.indexOf(it) } ?: -1
        setSelection(if (index >= 0) index else 0)
    }

    override fun onTouchEvent(event: MotionEvent?): Boolean {
        if (event == null || !isEnabled) return false
        return when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> true
            MotionEvent.ACTION_UP -> performClick()
            MotionEvent.ACTION_CANCEL -> true
            else -> true
        }
    }

    override fun performClick(): Boolean {
        if (!isEnabled) return false
        sendAccessibilityEvent(AccessibilityEvent.TYPE_VIEW_CLICKED)
        showSheet()
        return true
    }

    private fun showSheet() {
        if (options.isEmpty()) return
        val dialog = Dialog(context, R.style.Theme_ORACXPRED_BottomSheet)
        val density = resources.displayMetrics.density
        fun dp(value: Int): Int = (value * density).toInt()

        val sheet = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(18), dp(10), dp(18), dp(16))
            background = GradientDrawable().apply {
                setColor(Color.WHITE)
                val radius = dp(24).toFloat()
                cornerRadii = floatArrayOf(radius, radius, radius, radius, 0f, 0f, 0f, 0f)
            }
        }

        val handle = View(context).apply {
            background = GradientDrawable().apply {
                setColor(Color.rgb(210, 214, 228))
                cornerRadius = dp(2).toFloat()
            }
        }
        sheet.addView(handle, LinearLayout.LayoutParams(dp(42), dp(4)).apply {
            gravity = Gravity.CENTER_HORIZONTAL
            bottomMargin = dp(13)
        })

        val heading = TextView(context).apply {
            text = sheetTitle
            textSize = 18f
            setTextColor(INK)
            typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
            if (Build.VERSION.SDK_INT >= 28) isAccessibilityHeading = true
        }
        sheet.addView(heading, LinearLayout.LayoutParams(-1, -2))

        val hint = TextView(context).apply {
            text = "Touchez une option pour la sélectionner."
            textSize = 12f
            setTextColor(MUTED)
        }
        sheet.addView(hint, LinearLayout.LayoutParams(-1, -2).apply {
            topMargin = dp(4)
            bottomMargin = dp(10)
        })

        val rows = LinearLayout(context).apply { orientation = LinearLayout.VERTICAL }
        val selected = selectedItemPosition
        options.forEachIndexed { index, option ->
            val row = LinearLayout(context).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                minimumHeight = dp(52)
                setPadding(dp(12), dp(10), dp(12), dp(10))
                isClickable = true
                isFocusable = true
                contentDescription = option + if (index == selected) ", sélectionné" else ""
                background = if (index == selected) {
                    GradientDrawable().apply {
                        setColor(SOFT_PURPLE)
                        cornerRadius = dp(13).toFloat()
                        setStroke(dp(1), Color.rgb(220, 223, 247))
                    }
                } else {
                    selectableBackground(context)
                }
                setOnClickListener {
                    setSelection(index)
                    dialog.dismiss()
                }
            }
            val text = TextView(context).apply {
                this.text = option
                textSize = 16f
                setTextColor(if (index == selected) ACCENT_DARK else INK)
                typeface = Typeface.create(
                    "sans-serif",
                    if (index == selected) Typeface.BOLD else Typeface.NORMAL
                )
                maxLines = 3
            }
            row.addView(text, LinearLayout.LayoutParams(0, -2, 1f))
            if (index == selected) {
                val check = TextView(context).apply {
                    this.text = "✓"
                    textSize = 18f
                    setTextColor(ACCENT_DARK)
                    gravity = Gravity.CENTER
                    contentDescription = "Sélectionné"
                }
                row.addView(check, LinearLayout.LayoutParams(dp(28), dp(28)))
            }
            rows.addView(row, LinearLayout.LayoutParams(-1, -2))
        }

        val maxScroll = min(dp(430), (resources.displayMetrics.heightPixels * 0.58f).toInt())
        val scroll = MaxHeightScrollView(context, maxScroll).apply {
            isFillViewport = false
            clipToPadding = false
            addView(rows, LinearLayout.LayoutParams(-1, -2))
        }
        sheet.addView(scroll, LinearLayout.LayoutParams(-1, -2))

        val cancel = TextView(context).apply {
            text = "Annuler"
            textSize = 15f
            setTextColor(ACCENT_DARK)
            typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
            gravity = Gravity.CENTER
            minimumHeight = dp(50)
            isClickable = true
            isFocusable = true
            contentDescription = "Fermer la liste sans changer la sélection"
            background = GradientDrawable().apply {
                setColor(Color.rgb(248, 249, 253))
                cornerRadius = dp(13).toFloat()
                setStroke(dp(1), LINE)
            }
            setOnClickListener { dialog.dismiss() }
        }
        sheet.addView(cancel, LinearLayout.LayoutParams(-1, dp(50)).apply { topMargin = dp(12) })

        dialog.setContentView(sheet)
        dialog.setCanceledOnTouchOutside(true)
        dialog.setOnShowListener {
            dialog.window?.apply {
                setBackgroundDrawable(ColorDrawable(Color.TRANSPARENT))
                setLayout(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
                setGravity(Gravity.BOTTOM)
                addFlags(WindowManager.LayoutParams.FLAG_DIM_BEHIND)
                setDimAmount(0.45f)
                if (Build.VERSION.SDK_INT >= 21) {
                    statusBarColor = Color.TRANSPARENT
                    navigationBarColor = Color.TRANSPARENT
                }
            }
        }
        dialog.show()
        dialog.window?.apply {
            setLayout(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
            setGravity(Gravity.BOTTOM)
        }
    }

    private fun selectableBackground(context: Context): android.graphics.drawable.Drawable? {
        val attrs = context.obtainStyledAttributes(intArrayOf(android.R.attr.selectableItemBackground))
        return try {
            attrs.getDrawable(0)?.mutate()
        } finally {
            attrs.recycle()
        }
    }

    private class MaxHeightScrollView(context: Context, private val maxHeight: Int) : ScrollView(context) {
        override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
            val capped = MeasureSpec.makeMeasureSpec(maxHeight, MeasureSpec.AT_MOST)
            super.onMeasure(widthMeasureSpec, capped)
        }
    }

    private companion object {
        val INK: Int = Color.rgb(39, 49, 73)
        val MUTED: Int = Color.rgb(92, 102, 122)
        val ACCENT_DARK: Int = Color.rgb(89, 101, 199)
        val SOFT_PURPLE: Int = Color.rgb(240, 241, 255)
        val LINE: Int = Color.rgb(229, 232, 241)
    }
}
