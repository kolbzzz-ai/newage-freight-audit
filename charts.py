"""Chart builders for the app (Plotly).

Drawing only: every number shown comes from audit.py. Colors follow fixed roles:
blue/orange/violet for categories, red/amber/green only when a color means bad/watch/good.
"""

import textwrap

import pandas as pd
import plotly.graph_objects as go

import rules

# Categorical colors (identity). Violet instead of aqua, so green only ever means "good".
BLUE, ORANGE, VIOLET = "#2a78d6", "#eb6834", "#7a6ae0"
# Status colors (meaning), never reused for identity.
CRITICAL, SERIOUS, WARNING, GOOD = "#d03b3b", "#ec835a", "#fab219", "#0ca30c"
# Neutral, readable on light and dark backgrounds.
NEUTRAL = "#9a9890"
# Label text that reads on both light and dark backgrounds.
LABEL_GRAY = "#7d7c77"

LEAKAGE_COLORS = {
    "Over contract rate": BLUE,
    "Duplicate invoice": ORANGE,
    "Accessorial not allowed": VIOLET,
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
        hoverlabel=dict(font_size=13, align="left"),
        clickmode="event+select",
        dragmode=False,  # no zoom or pan: a normal cursor, and charts can't be dragged out of view
    )
    fig.update_xaxes(zeroline=False, fixedrange=True)
    fig.update_yaxes(showgrid=False, fixedrange=True)
    return fig


# Turn an audit reason into short tooltip lines: one line per reason, wrapped so it fits on screen.
def tooltip_lines(reason, width=55):
    lines = []
    for part in reason.split(" | "):
        lines += textwrap.wrap(part, width)
    return "<br>".join(lines)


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
            marker_color=color, customdata=list(zip(rows["Carrier"], rows["Reason"].map(tooltip_lines))),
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
         CRITICAL if gap >= 0 else GOOD),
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


# How many days after the promised date each order arrived, grouped by carrier.
def days_late_by_order(shipments):
    df = shipments.copy()
    df["Days"] = df["Days_Late"].fillna(0)
    # Carriers with the most late orders first, then each carrier's orders by ship date.
    late_count = df.groupby("Carrier")["Late"].transform("sum")
    df = df.assign(Late_Count=late_count).sort_values(["Late_Count", "Carrier", "Ship_Date"],
                                                      ascending=[False, True, True])
    df["Label"] = df["Carrier"].str.split().str[0] + " · " + df["Delivery_Type"] + " · " + df["Order_ID"]
    df["Status"] = [
        f"{days:.0f} days late" if late
        else "In transit" if in_transit
        else "On time · damaged on arrival" if damaged
        else "On time"
        for days, late, in_transit, damaged in zip(df["Days"], df["Late"], df["In_Transit"], df["Damaged"])
    ]

    fig = go.Figure()
    late = df[df["Late"]]
    fig.add_bar(
        name="Late", y=late["Label"], x=late["Days"], orientation="h", marker_color=CRITICAL,
        text=late["Status"], textposition="outside", textfont=dict(color=CRITICAL),
        customdata=late[["Promised_Delivery", "Actual_Delivery", "SKU"]],
        hovertemplate="<b>%{y}</b><br>Promised %{customdata[0]}, delivered %{customdata[1]}"
                      "<br>%{x:.0f} days late · SKU %{customdata[2]}<extra></extra>",
    )
    groups = [
        ("On time", ~df["Late"] & ~df["Damaged"] & ~df["In_Transit"], GOOD, "circle"),
        ("Damaged on arrival", df["Damaged"], SERIOUS, "x"),
        ("In transit", df["In_Transit"], NEUTRAL, "circle-open"),
    ]
    for name, mask, color, symbol in groups:
        rows = df[mask]
        if rows.empty:
            continue
        fig.add_scatter(
            name=name, y=rows["Label"], x=[0] * len(rows), mode="markers+text",
            marker=dict(size=12, color=color, symbol=symbol, line=dict(width=2, color=color)),
            text=rows["Status"], textposition="middle right", textfont=dict(color=LABEL_GRAY),
            customdata=rows[["Promised_Delivery", "SKU"]],
            hovertemplate="<b>%{y}</b><br>Promised %{customdata[0]} · " + name.lower()
                          + "<br>SKU %{customdata[1]}<extra></extra>",
        )
    fig.add_vline(x=0, line=dict(color=NEUTRAL, width=1))
    # Every row is labeled in words, so no legend is needed.
    fig.update_layout(showlegend=False,
                      yaxis=dict(categoryorder="array", categoryarray=df["Label"], autorange="reversed"))
    fig.update_xaxes(title=dict(text="Days after the promised date", font=dict(size=12)),
                     range=[-0.5, df["Days"].max() + 3.5], dtick=1)
    return finish(fig, "How late was each order?", 120 + 30 * len(df))


# Bars of what one light curbside shipment costs at each LTL carrier; the cheapest in blue.
def light_shipment_cost(table):
    df = table.sort_values("Light_Shipment_Cost", ascending=False)
    best = df["Light_Shipment_Cost"].min()
    colors = [BLUE if cost == best else NEUTRAL for cost in df["Light_Shipment_Cost"]]
    fig = go.Figure(go.Bar(
        y=df["Carrier"], x=df["Light_Shipment_Cost"], orientation="h", marker_color=colors,
        text=df["Light_Shipment_Cost"].map("${:,.2f}".format), textposition="outside",
        hovertemplate="<b>%{y}</b><br>$%{x:,.2f} for a light curbside shipment<extra></extra>",
    ))
    fig.update_xaxes(tickprefix="$", title=None, range=[0, df["Light_Shipment_Cost"].max() * 1.25])
    fig.update_layout(showlegend=False)
    return finish(fig, "Cost of a light curbside shipment (minimum + fuel)", 240)
