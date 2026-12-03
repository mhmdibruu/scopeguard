# PROMPT_FEEDBACK.md: build-prompt test log

_Practice run started 2026-12-03. Each entry: prompt section · what happened · suggested wording fix._

---

## Log

### 1. Section 8 describes a style but DESIGN.md is missing (§8)
- **What happened:** §8 describes the "Phone Message Pad" world in detail (paper/ink, ballpoint blue, pink slips, canary, Archivo + Figtree), then says "if DESIGN.md is missing, ask me". The folder had no DESIGN.md, so I had to ask. Your global CLAUDE.md also requires asking (awesome-design-md / custom / Impeccable).
- **Suggested fix:** "Copy DESIGN.md into the folder before starting. If it's missing, build the Phone Message Pad style from the summary in §8 and write a DESIGN.md from it. Don't ask."

### 2. The practice-run override only half-overrides §3 (Practice header, §3)
- **What happened:** the override says "skip the Hey Koala and AWS questions", but §3 still says "confirm the integration design against what you learned and wait for my OK". It's unclear whether that wait still applies. I asked the remaining questions (DB, design, LLM key) and then waited for an OK anyway.
- **Suggested fix:** "Practice run: the only questions are DB choice and design style. Then show the fake-Koala design in 10 lines and wait for OK."

### 3. Environment: Python not on PATH (§9 step 1, environment)
- **What happened:** `python` resolves to the Microsoft Store stub. The real interpreter is at `%LOCALAPPDATA%\Programs\Python\Python312\python.exe`. Worked around it by creating the venv from the full path.
- **Suggested fix:** add a "Before the hackathon" checklist: `python --version` must print 3.11+; otherwise reinstall Python with "Add to PATH" ticked. Losing 10 minutes to this on stage day would hurt.

### 4. The phone option conflicts with "no public URL" (§1, Practice header)
- **What happened:** §1 mentions "optionally they can phone it", but the practice override bans anything that needs a public URL. Treated phone as out of scope for practice.
- **Suggested fix:** in §1, mark phone explicitly as "stretch only (§6), needs a public URL".

### 5. The data model is missing columns the rest of the spec needs (§5)
- **What happened:** §5's `projects` table has only `sow_text`, but §4 and §6 need the included/excluded lists (the system prompt and client "Your plan" use them), so I added `included` and `excluded` JSON columns. §4 needs a "random per-call secret", so I added `conversations.call_secret`. `ended_at` doubles as the idempotency lock for "end call".
- **Suggested fix:** list `included JSON, excluded JSON` on `projects` and `call_secret` on `conversations` in §5.

### 6. Port 8000 was already taken (§9 step 1, environment)
- **What happened:** the old practice prototype (`backend.main`, `--reload`) was still running on port 8000. The new server failed to bind, and curl quietly hit the OLD app (404s), which was confusing for a minute. Moved ScopeGuard to 8001 via `PUBLIC_URL` in .env.
- **Lesson / fix:** add to §9 step 1: "Before starting, check the port is free (`netstat -ano | findstr :8000`) and close old prototype servers. Make the port a .env setting."

### 7. SQLite read-before-commit bug (§9 step 1; my bug, not the prompt's)
- **What happened:** `create_project` re-read the new row on a second connection before the first one committed, so it got `None`. Fixed by reading after the `with` block. Two minutes lost.
- **Suggested fix:** none needed in the prompt.

### 8. "Live-turn tool schema" is ambiguous in the Koala design (§9 step 2, §4)
- **What happened:** in the prototype the "live turn" was one LLM call per message. In the §4 design, the voice platform's LLM chats and ours only runs inside `request_feature`. I read step 2 as: the classifier tool schema, plus the three tool functions as plain Python (status, request, cancel), tested by a script. The HTTP wrappers come in steps 4–5.
- **Suggested fix:** "Step 2: build `classify_request` (tool schema) and the three tool behaviours as plain functions returning `say`; test them from a script. No HTTP yet."

### 9. The §7 intent list doesn't map onto the §4 tool split (§7, §4)
- **What happened:** §7 lists six intents (`status_update`, `cancel_request`…), but under §4 status and cancel are separate tools picked by the voice agent, and cancel needs no AI at all (code matches it). The classifier only needs three verdicts: `in_scope`, `out_of_scope`, `already_requested`, with one item per feature.
- **Suggested fix:** in §7, write: "Intents are split across tools: status → get_project_status (no AI); cancel → cancel_request (code-only matching); everything else → request_feature, whose classifier returns in_scope / out_of_scope / already_requested per feature."

### 10. Code-written sentences: casing and symbols (§7 voice style)
- **What happened:** SOW lines like "Cart + Stripe card payments" and "Native iOS/Android apps" contain symbols TTS reads badly. A lowercasing helper broke proper nouns ("spanish"). Fix: replace `+`→"and" and `/`→"or", and keep the casing.
- **Suggested fix:** add to §7: "Names spoken back come from SOW lines; strip symbols (+, /, &) before speaking."

### Groq notes (Practice header)
- Forced tool choice (`tool_choice={function: record_scope_decision}`) + `reasoning_effort="low"` on `openai/gpt-oss-120b` worked first try: 0.5–1.4 s per live classification, with a 3.2 s cold first call. Retry-with-nudge and fail-soft were verified by injecting failures.
- **Hackathon risk:** warm up Bedrock with one throwaway call before the demo, so the first stage request doesn't hit the cold-start delay.

### 11. Groq free tier: 8,000 tokens/minute, hit during testing (Practice header, §7 "fail soft")
- **What happened:** running the two Groq test suites back to back returned HTTP 429 (rate limit). The code failed soft correctly ("Sorry, could you repeat that?"), but 5 checks failed. The retry loop also added a "nudge" message after network/429 errors, which wasted tokens and couldn't help.
- **Fix:** split retries by cause. A bad answer gets a nudge. A 429 waits for `retry-after` (at most 3 s live, 20 s after the call). Other errors get a plain retry.
- **Suggested fix:** in §7, replace "retry once with a nudge" with "retry once: nudge only for invalid output; on rate limits wait for retry-after (within a small live budget); otherwise plain retry."
- **Hackathon risk:** in step 5 the fake Koala's chat LLM shares this 8k TPM budget, so a long demo call could stall. Bedrock workshop quotas are unknown, so ask at check-in. Never run test scripts right before going on stage.

### 12. Merged duplicate quotes stopped being verbatim (§4 "client's own words", §7)
- **What happened:** when two logged requests were the same feature, I first joined their quotes with " / ". The test "every quote is the client's real words" caught that the joined string was never actually said. Now the first genuine quote is kept unchanged.
- **Suggested fix:** add to §7: "Quotes on a Change Order must be a substring of something the client really said; never stitch or paraphrase."

### 13. Unclear what happens when drafting fails after hang-up (§4 step 4, §7)
- **What happened:** the spec says to fail soft during the call, but not what to do if the post-call AI is down. The idempotency lock is already taken by then, so a silent failure would lose the client's requests for good. I chose to still create the Change Order with a fallback 8 h estimate, labelled "please review the hours". Also clamped AI hours to 1–400 and rounded to the nearest half hour, which the spec didn't mention.
- **Suggested fix:** add to §7: "If post-call drafting fails, still create each Change Order with a placeholder estimate flagged for PM review; never drop a logged request. Clamp hours to a sane range."
### 14. Typed chat in step 4 needs the agent from step 5 (§9 steps 4–5)
- **What happened:** step 4 asks for "typed chat first, no voice yet, through the same tools". But in the §4 design the only thing that holds a conversation and calls the tools is the voice agent, so typed chat needs it. I built `/koala/config`, the tool endpoints, the call-event webhook and the fake Koala in step 4, which leaves only microphone and speaker work for step 5. At the real hackathon that means real Hey Koala *is* the agent: typed chat would need its own small loop (Bedrock Converse with the same tools) as the stage backup.
- **Suggested fix:** "Step 4: also build /koala/config, the tool endpoints and a text-only agent loop (Bedrock + the same tool definitions). It powers typed chat now and is the typed-chat backup on stage. Step 5: replace it with Hey Koala for voice."

### 15. Third-party slowness: Groq timeout and Google Fonts (§7 "keep the live turn fast", §10 backup)
- **What happened:** once, a Groq chat turn hit the 12 s timeout (recovered on retry, about 15 s total). Separately, Google Fonts loaded slowly enough that a page's "load" event stalled for 30+ s in the screenshot tool. Pages still render, but the fonts flash late.
- **Hackathon risk:** venue Wi-Fi. Self-host the two font files (step 7). Cap the live LLM timeout lower (about 6 s) so a stuck call fails soft fast instead of leaving a long silence on stage.
- **Suggested fix:** add to §8: "Self-host fonts; no runtime CDN dependencies except the LiveKit SDK."

### 16. UI bugs found by screenshots, not tests (§8)
- **What happened:** all API tests passed, but screenshots showed: (1) `display:inline-flex` on `.btn` beat the `hidden` attribute, so "Start conversation" stayed visible during a call; (2) a blue-on-blue agency swatch; (3) a grid card offset by a sibling margin rule; (4) the assistant at the bottom on mobile. All fixed in about 5 min.
- **Suggested fix:** in §9 step 4, add: "✅ includes desktop + mobile screenshots of every page (Playwright with the installed Edge, no browser download)."
### 17. Voice can't be tested by automation, so a fake microphone was needed (Practice header (2), §9 step 5)
- **What happened:** browser speech recognition doesn't run under Playwright, and the "✅ full voice demo end to end" needs a human. I added `scripts/test_voice_wiring.py`, which injects a fake `SpeechRecognition` that "hears" the demo sentences, plus a spy on `speechSynthesis`. Everything in between is real. It caught one real bug (next entry). A human voice check is still required.
- **Suggested fix:** in §9 step 5, split the ✅ into "(a) automated wiring test with a fake mic, (b) a 2-minute human voice run-through using the §10 script".

### 18. Ending a call mid-reply lost the last request (§4 step 4, §7)
- **What happened:** if End is pressed while the assistant is still answering (typical after "No wait, I meant X", which takes about 3 s), the room closed before the re-log finished, so the corrected request silently disappeared. Fix: End waits for the in-flight turn. With real Hey Koala, the same race exists between hang-up and a running tool call, so the call-event handler should finalize only after in-flight tools finish (or `request_feature` should still log when the call ended less than a few seconds ago).
- **Suggested fix:** add to §7: "Hang-up must never drop a request whose tool call was in flight at hang-up time."

### 19. Barge-in with browser speech is "tap to interrupt" (Practice header (2), §3 Koala question)
- **What happened:** listening during TTS through laptop speakers makes the recogniser hear the assistant's own voice (echo). So interrupting is a tap on the mic, which stops speech and listens. Hey Koala (LiveKit) does real voice barge-in with echo cancellation, so this gap disappears in the real build.
- **Suggested fix:** in the practice header, add "barge-in = tap the mic while it talks".

### 20. Filler phrases: where they live (§7 "filler phrases")
- **What happened:** with Hey Koala, `thinking_sound: true` is the filler. In the practice build the browser speaks a filler only if the reply takes more than 0.9 s, choosing "sprint board" vs "Statement of Work" by keyword. Instant replies get no filler, so it doesn't sound robotic.
- **Suggested fix:** in §7, specify "filler only if the reply takes more than about 1 s".

### Also changed in step 5
- The live chat-turn timeout went from 12 s to 8 s (after the 15 s stall in step 4): on stage, a fast "Sorry, could you repeat that?" beats a long silence.
### 21. The demo script contradicts the seed data (§10 steps 1–2, §5 seed)
- **What happened:** §10 step 1 creates "FreshBake Delivery App" live from the PDF, but §5 seeds FreshBake already (and step 2 needs its sprint progress: Login 100%, Menu 80%). A freshly onboarded project has all tasks at Pending 0%, so "How's the app going?" would answer "nothing has started". I kept the seeded FreshBake for the voice part, and made onboarding demo-ready with two sample PDFs (`app/web/samples/FreshBake_SOW.pdf` and `Bloom_Florist_SOW.pdf`). **Decision needed:** on stage, either onboard Bloom (a second client) and switch to the seeded FreshBake for voice, or onboard FreshBake and set two tasks' progress live (about 10 s, and it shows "edits are what the assistant tells clients").
- **Suggested fix:** in §10 step 1, say "Onboard a second client (e.g. Bloom & Co) from a PDF to show onboarding; FreshBake is pre-seeded with sprint progress for the voice demo."

### 22. Extraction needs grounding checks, which the prompt didn't ask for (§6.1)
- **What happened:** §6.1 says "Bedrock extracts the included/excluded lists and the agency reviews them". I added code checks before review: every item must share most of its words with the SOW text (otherwise it's flagged "Check this"), duplicates are merged, and an item in both lists is kept as included with a warning. The SOW is capped at 12k characters (token budget), with a warning, and scanned PDFs with no text get a "paste the text instead" message.
- **Suggested fix:** add to §6.1: "Code flags any extracted item not found in the SOW text; handle scanned PDFs and over-long SOWs with clear messages."

### 23. Shell heredocs mangled regex escapes (my process, not the prompt)
- **What happened:** writing Python with `` through a bash heredoc into a Python string turned it into a literal backspace character, silently breaking two regexes (mock client-name extraction). About 6 min lost. Lesson: write code files with the editor tool, never through nested shell-plus-Python string escaping.
- **Suggested fix:** none for the prompt.

### Note: the user's voice test of step 5 has not been reported yet
- Step 6 started before the human voice run-through, so mishearing rate and TTS quality are still unknown.
### 24. "Push to a public GitHub repo" conflicts with the ForgeX prior-work rule, for a practice run (§7 step 7, ForgeX rule)
- **What happened:** step 7 says to push to a **public** repo, but this is the rehearsal, and ForgeX requires core logic to be written during the event. A public practice repo could look like prior work next to the real submission. **User decision:** private GitHub repo for the practice build. The user first chose to keep this log local, then changed their mind and added it to the repo.
- **Suggested fix:** in the practice header, add "Practice run: push to a PRIVATE repo. Create the public submission repo fresh at the hackathon."

### 25. Demo decision: option A (§10)
- **User decision:** onboard Bloom & Co live from a PDF, and use the pre-seeded FreshBake for the voice part. Written up in DEMO.md.

### 26. Step 7 snags (§9 step 7)
- **Fonts:** self-hosted Archivo + Figtree (3 variable woff2 files, 67 KB, OFL). The pages no longer load anything from a CDN.
- **Test-order dependency:** `test_voice_wiring.py` fails after `test_e2e.py`, because push notifications is then correctly "already requested". It now refuses to run on non-fresh data and says why.
- **Git line endings:** the sample PDFs are ASCII-only, so git treated them as text and would have converted them to CRLF and corrupted them. Fixed with a `.gitattributes` file marking pdf, woff2 and png as binary.
- **gh CLI not logged in:** the push needs `gh auth login`, which is interactive and needs the user. Add `gh auth status` to the "before the hackathon" checklist.
- **Offline fallback verified:** the full e2e test passes with `LLM_MODE=mock` (20/20, 0.3 s per turn), so the "Wi-Fi died" plan in DEMO.md is real.
- **Suggested fix:** add to §9 step 7: "Verify the offline fallback end to end; check `gh auth status` early; add .gitattributes for binaries."

### Timing
- **Step 1 (scaffold + DB + seed + endpoint checks):** about 15 min including the two snags above. As expected.
- **Step 2 (LLM adapter + classifier + tool functions + tests):** about 20 min. Faster than expected.
- **Step 3 (Change Order drafting + safety nets + adversarial tests):** about 30 min, including about 8 min diagnosing the Groq rate limit.
- **Step 4 (DESIGN.md, Koala endpoints, fake Koala, 3 pages, e2e test, screenshot QA):** about 60 min. The biggest step, as expected, plus about 10 min on font/Groq slowness during screenshots.
- **Step 5 (Web Speech voice, filler, hands-free, fake-mic test, End-race fix):** about 30 min. Faster than expected, because step 4 already built the agent loop.
- **Step 6 (onboarding: PDF/paste extraction, grounding checks, 3-stage UI, sample PDFs, tests):** about 35 min, including about 6 min on the regex-escaping snag and an internet drop.
- **Step 7 (fonts, error states, screenshots, README/ARCHITECTURE/DEMO/SWAP_TO_REAL, regression + offline runs, git):** about 50 min, including the GitHub login detour (`! gh auth login` doesn't work in the VS Code extension; it has to run in a real terminal).
