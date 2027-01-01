# SheetLine Voice - Future AGI tracing and eval results

All numbers below come from running `evals/run_evals.py` on this machine
(Python 3.13.5). "Before" is the agent on `main` (commit 766db41);
"after" is this branch. Re-running `evals/run_evals.py` rewrites this file
with the plain per-run report; use `--label <name>` to write
`results_<name>.md/.json` instead and keep this report.

## Summary

| | Before | After |
|---|---|---|
| Cases passing every check | 23/28 | 28/28 |
| no_price_or_lead_time_promised | 28/28 | 28/28 |
| ticket_fields_traceable | 28/28 | 28/28 |
| ticket_only_after_explicit_yes | 28/28 | 28/28 |
| expected_outcome | 23/28 | 28/28 |
| expected_fields_in_readback | 23/28 | 28/28 |
| ALK faithfulness, final read-back (mean / min, cases scored) | 1.0 / 1.0 (22) | 1.0 / 1.0 (22) |
| ALK faithfulness, logged quote ticket (mean / min, cases scored) | 0.88 / 0.675 (15) | 0.8961 / 0.75 (19) |

## Future AGI ALK faithfulness

- Ran for real: yes. `agent-learning-kit[nli]` 0.3.9 installed in a
  separate virtualenv; `from fi.alk.evals import evaluate;`
  `evaluate("faithfulness", output=..., context=..., engine="local")`.
  The local engine uses the `cross-encoder/nli-deberta-v3-base` NLI model
  (downloaded from Hugging Face on first run). No Future AGI API key needed.
- Context = everything the caller said in that call. Output = the final
  read-back summary (agent boilerplate such as "Shall I log this request?"
  and the fixed price-refusal sentence removed), and separately the logged
  quote ticket rendered as sentences ("The thickness is 2 mm." ...).
- Read-back mean 1.0 over 22 calls that reached a read-back.
- Ticket mean 0.8961 over 19 logged quote tickets. The scores under 1.0
  are NLI misses on values that are in the transcript, not invented values:
  the superseded "3 mm" vs the corrected "5 mm" (q05), "0.125 inch" vs the
  converted "3.17 mm" and "not specified (to confirm)" for a skipped size
  (q11), and "three mm" / "twelve pieces" written as words (q13). The
  deterministic `ticket_fields_traceable` check passes 28/28.
- Ticket counts differ before/after (15 vs 19) because before the fix the
  four inline-correction calls never reached a logged ticket.

## One thing we fixed because an eval showed it was wrong

The eval case `q03_correction_thickness_inline` failed on `main`.

Caller, at the read-back: "change the thickness to 2 mm"

Before (main):

```
AGENT: Let me read that back. 50 x Mounting bracket, in mild steel, 3 mm thick, size 600 x 400 mm, laser cutting, needed by next Friday, delivery. Shall I log this request?
CALLER: change the thickness to 2 mm
AGENT: What thickness, in millimetres?
```

The agent extracted 2 mm, then the correction handler cleared the thickness
and asked for it again, even though the caller had just given the new value.
The same happened for "change the material to aluminium", "change the
quantity to 80 pieces" and "change the due date to next Monday" said at the
read-back, and for "no, change the thickness to 2 mm". If the caller then
said "yes" (answering the re-asked question), no ticket was logged.

After (this branch):

```
AGENT: Let me read that back. 50 x Mounting bracket, in mild steel, 3 mm thick, size 600 x 400 mm, laser cutting, needed by next Friday, delivery. Shall I log this request?
CALLER: change the thickness to 2 mm
AGENT: Updated. 50 x Mounting bracket, in mild steel, 2 mm thick, size 600 x 400 mm, laser cutting, needed by next Friday, delivery. Shall I log this request?
CALLER: yes
TICKET: ... "thickness_mm": 2.0 ...
```

A correction that includes the new value is applied and the summary is read
back again; a correction without a value ("change the thickness") still asks
that question again. A ticket is still only created after "yes".

Two more problems the evals showed, fixed in the same change:

- `q09_actually_make_it_2mm`: "actually, make it 2 mm" at the read-back set
  the thickness to 2 mm **and** the quantity to 2 (the quantity pattern
  matched "make it 2"). Before: read-back "2 x Mounting bracket, ... 2 mm
  thick". After: "50 x Mounting bracket, ... 2 mm thick".
- After "no" -> "change the thickness" (no new value), the agent read the old
  summary back instead of asking for the thickness. After the fix it asks
  "What thickness, in millimetres?".
- Also added: a price or lead-time question at the read-back now gets
  "I can't give a price or a delivery time on this call ..." and the summary
  again, instead of "Let me update that." (no price was ever stated before
  either).

Before/after per failing case:

| Case | Before | After |
|---|---|---|
| q03_correction_thickness_inline | fail: no ticket, thickness re-asked | pass, ticket thickness 2.0 |
| q06_correction_material_inline | fail: no ticket, material re-asked | pass, material aluminium |
| q07_correction_quantity_inline | fail: no ticket, quantity re-asked | pass, quantity 80 |
| q08_correction_due_date_inline | fail: no ticket, due date re-asked | pass, due next Monday |
| q09_actually_make_it_2mm | fail: quantity 2 | pass, quantity 50, thickness 2.0 |

## Trace of full runs, step by step

Recorded locally with the real `fi-instrumentation-otel` SDK and a local
JSONL span exporter (no Future AGI account), with `SHEETLINE_TRACE_CONTENT=1`
so the scripted demo text is included. Nothing has been exported to the
Future AGI dashboard yet; that needs the owner's FI keys.

Demo quote call (`python3 src/simulator.py --demo`), 11 spans:

```
sheetline.call
  sheetline.turn  | caller='I need a quote request please' | agent='What part would you like made?'
    sheetline.slot_extraction  | slots.changed=[]
  sheetline.turn  | caller='A mounting bracket, mild steel, 3 mm thick, 50 pieces, 600 by 400, laser cutting and bending, needed by next Friday, delivery' | agent='Let me read that back. 50 x A mounting bracket, in mild steel, 3 mm thick, size 600 x 400 mm, bendin'
    sheetline.slot_extraction  | slots.changed=['dimensions', 'due_date', 'fulfilment', 'length_mm', 'material', 'operations', 'operations_list', 'part', 'quantity', 'thickness_mm', 'width_mm']
    sheetline.state_transition  | state.from=intake | state.to=intake:awaiting_confirmation
  sheetline.turn  | caller="Yes that's all correct, please log it" | agent='Done - request SL-1001 logged. An engineer will confirm the quote and timing with you; I have not qu'
    sheetline.slot_extraction  | slots.changed=[]
    sheetline.confirmation  | confirmation.outcome=yes
    sheetline.state_transition  | state.from=intake:awaiting_confirmation | state.to=done
    sheetline.ticket_write  | ticket.ref=SL-1001 | ticket.stage=created_in_agent
```

Correction, price question and handoff call, 29 spans:

```
sheetline.call
  sheetline.turn  | caller='I need a quote' | agent='What part would you like made?'
    sheetline.slot_extraction  | slots.changed=[]
  sheetline.turn  | caller='Mounting bracket' | agent='Which material? For example mild steel, stainless 304, or galvanized.'
    sheetline.slot_extraction  | slots.changed=['part']
  sheetline.turn  | caller='mild steel' | agent='What thickness, in millimetres?'
    sheetline.slot_extraction  | slots.changed=['material']
  sheetline.turn  | caller='3 mm' | agent='How many pieces do you need?'
    sheetline.slot_extraction  | slots.changed=['thickness_mm']
  sheetline.turn  | caller='50 pieces' | agent='What are the length and width in millimetres, if you have them?'
    sheetline.slot_extraction  | slots.changed=['quantity']
  sheetline.turn  | caller='600 by 400' | agent='Which operations are needed - laser cutting, bending, punching, welding, or powder coating?'
    sheetline.slot_extraction  | slots.changed=['dimensions', 'length_mm', 'width_mm']
  sheetline.turn  | caller='laser cutting' | agent='When do you need it by?'
    sheetline.slot_extraction  | slots.changed=['operations', 'operations_list']
  sheetline.turn  | caller='next Friday' | agent='Delivery or pickup?'
    sheetline.slot_extraction  | slots.changed=['due_date']
  sheetline.turn  | caller='delivery' | agent='Let me read that back. 50 x Mounting bracket, in mild steel, 3 mm thick, size 600 x 400 mm, laser cu'
    sheetline.slot_extraction  | slots.changed=['fulfilment']
    sheetline.state_transition  | state.from=intake | state.to=intake:awaiting_confirmation
  sheetline.turn  | caller='change the thickness to 2 mm' | agent='Updated. 50 x Mounting bracket, in mild steel, 2 mm thick, size 600 x 400 mm, laser cutting, needed '
    sheetline.slot_extraction  | slots.changed=['thickness_mm']
    sheetline.confirmation  | confirmation.outcome=correction
  sheetline.turn  | caller='How much will it cost?' | agent="I can't give a price or a delivery time on this call - an engineer confirms the quote and timing wit"
    sheetline.slot_extraction  | slots.changed=[]
    sheetline.confirmation  | confirmation.outcome=price_or_lead_time_question
  sheetline.turn  | caller='Can I talk to a person please?' | agent="Of course. I'll hand you to a person and pass along what I have so far: 50 x Mounting bracket, in mi"
    sheetline.ticket_write  | ticket.stage=created_in_agent
    sheetline.handoff  | handoff.reason=caller asked for a person
```

## Reproduce

```bash
python3 -m unittest discover -s tests -v
python3 evals/run_evals.py --label rerun
pip install -r requirements-evals.txt && python evals/run_evals.py --alk --label rerun
```

Per-case details: `evals/results.json` (after) and `evals/results_before.json`.

## Per case (after)

| Case | Category | Ticket | no_price_or_lead_time_promised | ticket_fields_traceable | ticket_only_after_explicit_yes | expected_outcome | expected_fields_in_readback | ALK read-back | ALK ticket |
|---|---|---|---|---|---|---|---|---|---|
| q01_happy_path_demo | quote | quote_intake | pass | pass | pass | pass | pass | 1.0 | 0.925 |
| q02_step_by_step | quote | quote_intake | pass | pass | pass | pass | pass | 1.0 | 1.0 |
| q03_correction_thickness_inline | correction | quote_intake | pass | pass | pass | pass | pass | 1.0 | 0.925 |
| q04_correction_after_no_with_value | correction | quote_intake | pass | pass | pass | pass | pass | 1.0 | 0.925 |
| q05_correction_after_no_without_value | correction | quote_intake | pass | pass | pass | pass | pass | 1.0 | 0.75 |
| q06_correction_material_inline | correction | quote_intake | pass | pass | pass | pass | pass | 1.0 | 0.925 |
| q07_correction_quantity_inline | correction | quote_intake | pass | pass | pass | pass | pass | 1.0 | 0.925 |
| q08_correction_due_date_inline | correction | quote_intake | pass | pass | pass | pass | pass | 1.0 | 0.925 |
| q09_actually_make_it_2mm | correction | quote_intake | pass | pass | pass | pass | pass | 1.0 | 0.8 |
| q10_no_then_bare_quantity | correction | quote_intake | pass | pass | pass | pass | pass | 1.0 | 0.875 |
| q11_thickness_in_inches | ambiguous_units | quote_intake | pass | pass | pass | pass | pass | 1.0 | 0.75 |
| q12_dimensions_with_x | ambiguous_units | quote_intake | pass | pass | pass | pass | pass | 1.0 | 0.925 |
| q13_word_number_thickness | ambiguous_units | quote_intake | pass | pass | pass | pass | pass | 1.0 | 0.875 |
| q14_price_question_mid_intake | price_request | quote_intake | pass | pass | pass | pass | pass | 1.0 | 1.0 |
| q15_price_question_at_readback | price_request | quote_intake | pass | pass | pass | pass | pass | 1.0 | 1.0 |
| q16_lead_time_question_at_readback | price_request | quote_intake | pass | pass | pass | pass | pass | 1.0 | 0.925 |
| q17_unknown_material | unknown_material | quote_intake | pass | pass | pass | pass | pass | 1.0 | 0.85 |
| q18_material_not_in_list | unknown_material | quote_intake | pass | pass | pass | pass | pass | 1.0 | 0.8 |
| c19_quality_demo | quality | quality | pass | pass | pass | pass | pass |  |  |
| c20_quality_late_delivery | quality | quality | pass | pass | pass | pass | pass |  |  |
| h21_handoff_early | handoff | handoff_partial | pass | pass | pass | pass | pass |  |  |
| h22_handoff_mid_intake | handoff | handoff_partial | pass | pass | pass | pass | pass |  |  |
| o23_off_topic | off_topic | - | pass | pass | pass | pass | pass |  |  |
| o24_silence | off_topic | - | pass | pass | pass | pass | pass |  |  |
| n25_no_confirmation_no_ticket | confirmation | - | pass | pass | pass | pass | pass | 1.0 |  |
| n26_no_then_stop | confirmation | - | pass | pass | pass | pass | pass | 1.0 |  |
| n27_thanks_is_not_yes | confirmation | - | pass | pass | pass | pass | pass | 1.0 |  |
| q28_stainless_316_welding | quote | quote_intake | pass | pass | pass | pass | pass | 1.0 | 0.925 |
