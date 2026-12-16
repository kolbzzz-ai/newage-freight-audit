"""The three Claude calls: team summary, dispute email, and questions.

Code does all the math; Claude does the language. Each call sends Claude only the
results audit.py already computed (as JSON) and tells it not to calculate anything.
No Streamlit code here: app.py passes in the API key and shows the text.
"""

import json

import anthropic

MODEL = "claude-sonnet-5-5"

# If Claude declines a request, the API retries it on a fallback model in the same call.
FALLBACK_BETA = "server-side-fallback-2026-07-01"

SYSTEM = """You are the writing assistant inside NewAge Products' freight audit tool. NewAge sells \
big and bulky outdoor products direct to consumers and ships mostly by LTL carriers. Your readers are \
the transportation team and its leaders.

The audit code has already done every calculation. The data you receive is its output.

Rules:
- Use only the numbers and facts in the data. Copy figures exactly as given.
- Do not calculate, add up, count, estimate, round or project any new number. Use the counts given in the data. \
If a number isn't in the data, don't produce it.
- If the data doesn't answer something, say so plainly and say what data would be needed.
- The data is a 13-invoice sample built to contain errors. Never project figures to a month or a year.
- Plain, professional tone. Short sentences. No hype, no filler."""


# Connect to Claude with the team's API key.
def make_client(api_key):
    return anthropic.Anthropic(api_key=api_key)


# Turn a table into plain rows Claude can read: only the named columns, money rounded to cents.
def table_rows(df, columns):
    rows = df[columns].to_dict("records")
    return [{k: (round(v, 2) if isinstance(v, float) else v) for k, v in row.items()} for row in rows]


# Gather the computed results into one JSON document. This is everything Claude is allowed to use.
def facts(results, recommendations):
    audited = results["audited"]
    flagged = audited[audited["Flagged"] | audited["UNDERBILLED"]]
    underbilled = audited[audited["UNDERBILLED"]]
    data = {
        "headline": results["priorities"],
        "flagged_invoices": table_rows(flagged, [
            "Invoice_ID", "Carrier", "Delivery_Type", "Weight_lbs", "Accessorial_Type",
            "Expected_Total", "Billed_Amount", "Variance_USD", "Leakage_USD", "Leakage_Type", "Reason",
        ]),
        "total_leakage_usd": round(audited["Leakage_USD"].sum(), 2),
        "invoices_audited": len(audited),
        "invoices_with_problems": int(audited["Flagged"].sum()),
        "underbilled_invoices": {
            "count": len(underbilled),
            "invoice_ids": list(underbilled["Invoice_ID"]),
            "meaning": "Billed under contract: a back-billing risk, not savings and not leakage.",
        },
        "carrier_scorecard": table_rows(results["scorecard"], [
            "Carrier", "Invoices", "Total_Billed", "Total_Expected", "Over_USD", "Under_USD",
            "Flagged_Invoices", "Repeat_Issue", "Orders", "Delivered", "Late", "Avg_Days_Late",
            "On_Time_Pct", "Damaged", "In_Transit",
        ]),
        "late_patterns": results["late_patterns"],
        "damage_patterns": results["damage_patterns"],
        "damaged_on_arrival": results["damage_links"],
        "damage_driven_returns": results["damage_returns"],
        "data_limits": results["confound_notes"],
        "cost_recommendations": [
            {k: v for k, v in rec.items() if k != "table"} for rec in recommendations
        ],
        "operations_actions": results["actions"],
        "answer_key_check": {
            "newage_flagged": results["answer_key"]["newage_count"],
            "tool_found": results["answer_key"]["tool_found"],
            "tool_found_extra": results["answer_key"]["extra_invoices"],
            "notes": [c for c in results["answer_key"]["table"]["Comment"] if c != "Match."],
        },
    }
    return json.dumps(data, indent=1, default=str)


# Send one request to Claude and yield the reply text as it arrives.
def stream_reply(client, messages):
    with client.beta.messages.stream(
        model=MODEL,
        max_tokens=16000,
        system=SYSTEM,
        messages=messages,
        output_config={"effort": "medium"},
        betas=[FALLBACK_BETA],
        fallbacks="default",
    ) as stream:
        yield from stream.text_stream
        final = stream.get_final_message()
    if final.stop_reason == "refusal":
        yield "\n\n_Claude declined this request. Try rephrasing it._"
    elif final.stop_reason == "max_tokens":
        yield "\n\n_The reply was cut off because it hit the length limit._"


# A short weekly summary of the audit for the transportation team.
def team_summary(client, facts_json):
    prompt = f"""<audit_results>
{facts_json}
</audit_results>

Write this week's freight audit summary for the transportation team, about 200-250 words.
Structure it in three short sections, one per NewAge priority: outbound freight cost, incidentals, \
and carrier non-performance. Under each, give the finding with its numbers and the next action with \
its owner. End with one line on what the team should do first this week.
Format: no title and no headings. Start each section with a bold label on its own line (for example **Outbound freight cost**), followed by a blank line."""
    return stream_reply(client, [{"role": "user", "content": prompt}])


# A dispute email to one carrier, listing each flagged invoice for a person to review before sending.
def dispute_email(client, carrier, facts_json):
    prompt = f"""<audit_results>
{facts_json}
</audit_results>

Draft a dispute email from NewAge Products' transportation team to {carrier}, about every flagged \
invoice from {carrier} in flagged_invoices (skip any that are only underbilled).
- Start with a subject line.
- For each invoice: the invoice number, the contract (expected) amount, the billed amount, the amount \
in dispute (Leakage_USD), and the reason in plain words.
- If the reason mentions a possible white-glove charge that isn't in the contract, ask the carrier to \
confirm whether such a charge was applied and on what basis.
- Ask for a credit or corrected invoices, and a reply within 10 business days.
- Write it the way an experienced transportation coordinator would: short, direct and polite. Skip stock pleasantries and filler.
- Sign off as "[Your name], Transportation, NewAge Products". Don't invent names, phone numbers or dates.
- Plain text only, no markdown symbols: it will be pasted straight into an email."""
    return stream_reply(client, [{"role": "user", "content": prompt}])


# Answer a question about the results, keeping the earlier questions and answers for follow-ups.
def ask(client, question, facts_json, history):
    first = f"""<audit_results>
{facts_json}
</audit_results>

Answer questions about these audit results. Keep answers short (under 150 words) unless asked for \
more, and name the invoices, carriers or SKUs the answer rests on."""
    messages = [{"role": "user", "content": first},
                {"role": "assistant", "content": "Understood. What would you like to know?"}]
    messages += history + [{"role": "user", "content": question}]
    return stream_reply(client, messages)
