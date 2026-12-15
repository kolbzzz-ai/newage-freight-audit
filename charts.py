"""Chart builders for the app (Plotly).

Drawing only: every number shown comes from audit.py. Colors follow fixed roles:
blue/orange/aqua for categories, red/amber/green only when a color means bad/watch/good.
"""

import pandas as pd
import plotly.graph_objects as go

import rules

# Categorical slots (identity), in fixed order.
BLUE, ORANGE, AQUA = "#2a78d6", "#eb6834", "#1baf7a"
# Status colors (meaning), never reused for identity.
CRITICAL, SERIOUS, WARNING, GOOD = "#d03b3b", "#ec835a", "#fab219", "#0ca30c"
# Neutral, readable on light and dark backgrounds.
NEUTRAL = "#9a9890"
# Label text that reads on both light and dark backgrounds.
LABEL_GRAY = "#7d7c77"

LEAKAGE_COLORS = {
    "Over contract rate": BLUE,
    "Duplicate invoice": ORANGE,
    "Accessorial not allowed": AQUA,
}


# Apply the shared look: title, height, thin rounded bars, quiet axes, legend on top.
def finish(fig, title, height, legend_below=False):
    legend = dict(orientation="h", yanchor="bottom", y=1.0, x=0, title=None)
    if legend_below:
        legend.update(yanchor="top", y=-0.06)
    fig.update_layout(
        title=dict(text=title, x=0, font=dict(size=15)),
        height=height,
        margin=dict(l=0, r=24, t=56, b=60 if legend_below else 8),
        bargap=0.35,
        barcornerradius=4,
        legend=legend,
        hoverlabel=dict(font_size=13),
        clickmode="event+select",
        dragmode=False,  # no zoom or pan: a normal cursor, and charts can't be dragged out of view
    )
    fig.update_xaxes(zeroline=False, fixedrange=True)
    fig.update_yaxes(showgrid=False, fixedrange=True)
    return fig


# Horizontal bars of dollars at risk per flagged invoice, colored by kind of leakage.
def leakage_by_invoice(audited):
    leaks = audited[audited["Leakage_USD"] > 0].sort_values("Leakage_USD")
    fig = go.Figure()
    for kind, color in LEAKAGE_COLORS.items():
        rows = leaks[leaks["Leakage_Type"] == kind]
        if rows.empty:
            continue
        fig.add_bar(
            name=kind, y=rows["Invoice_ID"], x=rows["Leakage_USD"], orientation="h",
            marker_color=color, customdata=rows[["Carrier", "Reason"]],
            text=rows["Leakage_USD"].map("${:,.0f}".format), textposition="outside",
            hovertemplate="<b>%{y}</b> · %{customdata[0]}<br>$%{x:,.2f} at risk<br>%{customdata[1]}<extra></extra>",
        )
    total = leaks["Leakage_USD"].sum()
    fig.update_layout(barmode="stack", yaxis=dict(categoryorder="array", categoryarray=leaks["Invoice_ID"]))
    fig.update_xaxes(tickprefix="$", title=None, range=[0, leaks["Leakage_USD"].max() * 1.15])
    return finish(fig, f"Where ${total:,.2f} leaks · click a bar to inspect", 60 + 34 * len(leaks))


# Step-by-step bars for one invoice: base + fuel + accessorial = expected, then the gap to billed.
def invoice_breakdown(row):
    gap = row["Billed_Amount"] - row["Expected_Total"]
    base, fuel, acc = row["Base"], row["Fuel"], row["Allowed_Accessorial"]
    steps = [
        ("Base", 0, base, BLUE),
        ("Fuel", base, fuel, BLUE),
        ("Accessorial", base + fuel, acc, BLUE),
        ("Expected", 0, row["Expected_Total"], NEUTRAL),
        ("Over" if gap >= 0 else "Under", min(row["Expected_Total"], row["Billed_Amount"]), abs(gap),
         CRITICAL if gap >= 0 else WARNING),
        ("Billed", 0, row["Billed_Amount"], NEUTRAL),
    ]
    labels, bases, heights, colors = zip(*steps)
    fig = go.Figure(go.Bar(
        x=labels, y=heights, base=bases, marker_color=colors,
        text=[f"${h:,.2f}" for h in heights], textposition="outside",
        hovertemplate="%{x}: $%{y:,.2f}<extra></extra>",
    ))
    fig.update_yaxes(tickprefix="$", title=None, rangemode="tozero")
    fig.update_layout(showlegend=False, uniformtext=dict(mode="hide", minsize=10))
    return finish(fig, f"{row['Invoice_ID']} · {row['Carrier']} · {row['Weight_lbs']:g} lb", 340)


# Bars of dollars over contract per carrier; carriers with a repeat issue in red.
def over_by_carrier(scorecard):
    df = scorecard.sort_values("Over_USD")
    colors = [CRITICAL if repeat else NEUTRAL for repeat in df["Repeat_Issue"]]
    fig = go.Figure(go.Bar(
        y=df["Carrier"], x=df["Over_USD"], orientation="h", marker_color=colors,
        customdata=df[["Flagged_Invoices", "Invoices"]],
        text=df["Over_USD"].map("${:,.0f}".format), textposition="outside",
        hovertemplate="<b>%{y}</b><br>$%{x:,.2f} over contract<br>%{customdata[0]} of %{customdata[1]} invoices flagged<extra></extra>",
    ))
    fig.update_xaxes(tickprefix="$", title=None, range=[0, df["Over_USD"].max() * 1.18])
    fig.update_layout(showlegend=False)
    return finish(fig, "$ over contract · red = repeat issue · click to filter", 300)


# Bars of on-time % per carrier and delivery type, colored good / watch / bad.
def on_time_by_carrier(perf_by_type):
    df = perf_by_type.copy()
    df["Label"] = df["Carrier"] + " · " + df["Delivery_Type"]
    df = df.sort_values("On_Time_Pct", ascending=False)
    late_line = 100 - rules.LATE_PATTERN_RATE_PCT
    colors = [GOOD if pct >= 90 else CRITICAL if pct <= late_line else WARNING for pct in df["On_Time_Pct"]]
    fig = go.Figure(go.Bar(
        y=df["Label"], x=df["On_Time_Pct"], orientation="h", marker_color=colors,
        customdata=df[["Late", "Delivered", "Avg_Days_Late"]].fillna(0),
        text=[f"{pct:.0f}%" if pct > late_line else f"<b>{pct:.0f}% · {late:g} of {delivered:g} late</b>"
              for pct, late, delivered in zip(df["On_Time_Pct"], df["Late"], df["Delivered"])],
        textposition="outside",
        textfont=dict(color=[CRITICAL if pct <= late_line else LABEL_GRAY for pct in df["On_Time_Pct"]]),
        hovertemplate="<b>%{y}</b><br>%{x:.0f}% on time<br>%{customdata[0]} of %{customdata[1]} late"
                      "<br>avg %{customdata[2]:.1f} days late<extra></extra>",
    ))
    fig.update_xaxes(range=[0, 115], ticksuffix="%", title=None)
    fig.update_layout(showlegend=False)
    return finish(fig, "On-time delivery · green ≥ 90%, red = late pattern", 300)


# Bars of damage rate per SKU against the industry benchmark and the elevated/severe lines.
def sku_damage(skus):
    df = skus.sort_values("Damage_Rate_Pct")
    level = df["Severe_Damage"].map({True: "Severe"}).fillna(
        df["Elevated_Damage"].map({True: "Elevated", False: "Within range"}))
    fig = go.Figure()
    for name, color in [("Severe", CRITICAL), ("Elevated", SERIOUS), ("Within range", NEUTRAL)]:
        rows = df[level == name]
        fig.add_bar(
            name=name, y=rows["Product_Name"], x=rows["Damage_Rate_Pct"], orientation="h",
            marker_color=color, customdata=rows[["SKU", "Return_Rate_Pct", "Return_Reason_Primary"]],
            text=rows["Damage_Rate_Pct"].map("{:g}%".format), textposition="outside",
            hovertemplate="<b>%{y}</b> (%{customdata[0]})<br>Damage %{x:g}%<br>Returns %{customdata[1]:g}%"
                          " · main reason: %{customdata[2]}<extra></extra>",
        )
    benchmark = rules.LTL_DAMAGE_BENCHMARK_PCT
    lines = {
        benchmark: f"{benchmark:g}%<br>industry",
        benchmark * rules.ELEVATED_DAMAGE_MULTIPLE: f"{benchmark * rules.ELEVATED_DAMAGE_MULTIPLE:.1f}%<br>elevated",
        benchmark * rules.SEVERE_DAMAGE_MULTIPLE: f"{benchmark * rules.SEVERE_DAMAGE_MULTIPLE:.1f}%<br>severe",
    }
    for value in lines:
        fig.add_vline(x=value, line=dict(color=NEUTRAL, width=1, dash="dot"))
    fig.update_layout(barmode="stack", yaxis=dict(categoryorder="array", categoryarray=df["Product_Name"]),
                      legend_traceorder="normal")
    fig.update_xaxes(title=None, range=[0, df["Damage_Rate_Pct"].max() * 1.2],
                     tickvals=list(lines), ticktext=list(lines.values()))
    return finish(fig, "SKU damage rate vs. industry benchmark", 380)


# Promised vs. actual delivery date for each order, with a line showing how late it was.
def delivery_timeline(shipments):
    df = shipments.sort_values(["Carrier", "Ship_Date"]).copy()
    df["Label"] = df["Order_ID"] + " · " + df["Carrier"].str.split().str[0] + " · " + df["Delivery_Type"]
    df["Promised"] = pd.to_datetime(df["Promised_Delivery"])
    df["Actual"] = pd.to_datetime(df["Actual_Delivery"])
    fig = go.Figure()
    for _, row in df[df["Late"]].iterrows():
        fig.add_scatter(x=[row["Promised"], row["Actual"]], y=[row["Label"]] * 2, mode="lines",
                        line=dict(color=CRITICAL, width=2), showlegend=False, hoverinfo="skip")
    fig.add_scatter(
        name="Promised", x=df["Promised"], y=df["Label"], mode="markers",
        marker=dict(size=11, color="rgba(0,0,0,0)", line=dict(color=NEUTRAL, width=2)),
        hovertemplate="<b>%{y}</b><br>Promised %{x|%b %d}<extra></extra>",
    )
    groups = [
        ("Delivered on time", df["Delivered"] & ~df["Late"] & ~df["Damaged"], GOOD, "circle"),
        ("Delivered late", df["Late"], CRITICAL, "circle"),
        ("Damaged on arrival", df["Damaged"], SERIOUS, "x"),
    ]
    for name, mask, color, symbol in groups:
        rows = df[mask]
        fig.add_scatter(
            name=name, x=rows["Actual"], y=rows["Label"], mode="markers",
            marker=dict(size=12, color=color, symbol=symbol),
            customdata=rows[["Days_Late", "SKU"]].fillna(0),
            hovertemplate="<b>%{y}</b><br>Delivered %{x|%b %d}<br>%{customdata[0]:.0f} days late"
                          " · SKU %{customdata[1]}<extra></extra>",
        )
    transit = df[df["In_Transit"]]
    if not transit.empty:
        fig.add_scatter(name="In transit", x=transit["Promised"], y=transit["Label"], mode="text",
                        text=["   in transit →"] * len(transit), textposition="middle right",
                        hoverinfo="skip", showlegend=False)
    fig.update_yaxes(autorange="reversed")
    fig.update_xaxes(title=None, tickformat="%b %d")
    return finish(fig, "Promised vs. actual delivery, by order", 140 + 32 * len(df), legend_below=True)
