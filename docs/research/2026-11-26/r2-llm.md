# R2: script-writing model for the $0 pipeline (as of 2026-11-26)

Method note: the sandbox proxy blocked ai.google.dev, docs.github.com, github.blog and most third-party blogs for direct fetch, and curl failed. Only code.claude.com could be fetched directly. Everything else comes from WebSearch result summaries. Labels:
- VERIFIED = read directly on an official page.
- REPORTED = third-party page or search summary, or an official page seen only through a search snippet. Re-check in the provider console before relying on it.

Repo reading: src/autopilot/llm.py makes one Gemini `generateContent` REST call with `responseMimeType: application/json` and no `systemInstruction` or schema. Retries are 5/20/60 s on 429 and 5xx. The model alias is `gemini-flash-lite-latest`.

## 1. Gemini API free tier

Free-tier limits changed a lot in 2026 and Google no longer publishes a static free-tier table. The limits are shown per project in AI Studio.

REPORTED:
- Pro-class models (2.5 Pro, 3.1 Pro) were removed from the free API tier on 2026-04-01. https://www.aipricing.guru/news/google-ends-free-gemini-pro-api-access/
- Reported October 2026 AI Studio readings (an aggregator blog also lists a "Gemini 3.8 Flash"):
  - Flash models (3.8, 3.6, 3, 2.5): about 5 RPM, 250k TPM, **20 RPD**.
  - Flash-Lite (3.5 and 3.1): about 15 RPM, **500 RPD**.
  - Pro: 0.
  - Gemma 3 and 4: about 30 RPM, 15k TPM, 14,400 RPD.
  - Sources: https://imisofts.com/blog/gemini-api-free-tier-limits/ and https://www.memetik.ai/guides/gemini-api-free-tier-limits
- Older 2025-era figures (10 RPM / 500 RPD for 2.5 Flash, 1,500 RPD for Flash) are outdated.
- gemini-2.5-flash and 2.5-pro are being closed to new users. One source says 2.5-flash routes to 3.5-flash-lite from 2026-12-01. https://dev.to/hassann/gemini-api-free-tier-in-2026-limits-models-and-when-you-get-billed-4081
- Google's deprecations page lists gemini-3.5-flash-lite as launched 2026-07-21 with no shutdown date. https://ai.google.dev/gemini-api/docs/deprecations
- `gemini-flash-lite-latest` is a moving alias. I could not confirm what it points to today. The pipeline's quality and quota can change silently when Google repoints it. Pin an explicit model ID.

Google Search grounding:
- It is not free on the free tier for Gemini 3.x. Pricing is 5,000 grounded prompts per month (shared across 3.x models) on a paid account, then $14 per 1,000. https://discuss.ai.google.dev/t/gemini-3-x-search-grounding-free-usage-not-included-anymore/167664 and https://discuss.ai.google.dev/t/google-search-grounding/191945
- Reports of 429 RESOURCE_EXHAUSTED after the monthly allowance is used up.
- One search summary says 500 grounded requests per day are free on 2.5 Flash and Flash-Lite. That conflicts with the forum posts and is probably stale, and 2.5 is being retired. Treat free grounding as unavailable. This pipeline already supplies its own sources, so it does not need grounding.

Structured output and system instructions:
- Gemini supports `generationConfig.responseMimeType: "application/json"` with `responseSchema` (OpenAPI subset) or `responseJsonSchema` (JSON Schema), and `systemInstruction`. These are API features and not tied to billing tier, so I expect them to work on the free tier. I did not re-verify this on the official doc this session because ai.google.dev was blocked. Test with one call.
- The pipeline currently sends no schema. Adding `responseJsonSchema` with required fields (title, sections[], claims[{quote, source_id}]) removes most JSON-parse retries.

## 2. GitHub Models from Actions

**Not viable. GitHub Models was fully retired on 2026-07-30.** The playground, model catalog, inference API and BYOK are all gone. Brownouts ran on 7/16 and 7/23. The `models: read` permission has nothing to call.
- REPORTED (official GitHub changelog URLs seen in search results; the pages were not fetchable):
  - https://github.blog/changelog/2026-07-01-github-models-is-being-fully-retired-on-july-30-2026/
  - https://github.blog/changelog/2026-07-30-github-models-is-now-retired/
- GitHub points to Microsoft Foundry or Copilot as alternatives. Neither is a free `GITHUB_TOKEN` route.
- Last known free limits before retirement (REPORTED, now moot): low-tier models 15 RPM and 150 RPD, high-tier (GPT-4o class and o-series) 10 RPM and 50 RPD, with caps of 8k input and 4k output tokens per request. An 8k-prompt plus 3k-answer would have been borderline on input. https://fast.io/resources/github-models-rate-limit/

## 3. Claude subscription in GitHub Actions (claude-code-action / `claude -p`)

Officially supported mechanism. VERIFIED at https://code.claude.com/docs/en/github-actions and https://code.claude.com/docs/en/authentication:
- The `claude-code-action` accepts `claude_code_oauth_token`, a token from `claude setup-token`. This works for Pro, Max, Ultra, Team and Enterprise plans.
- The token is valid for one year and can only make model requests. It cannot use Remote Control or claude.ai connectors. `--bare` mode ignores it.
- The docs say "If you authenticate with an OAuth token, runs use your Claude subscription instead of API billing."
- The docs list `CLAUDE_CODE_OAUTH_TOKEN` as meant for "CI pipelines and scripts where browser login isn't available".
- The scheduled-workflow example in the Actions doc uses a `schedule:` cron trigger with `prompt:` and `claude_args:`.
- Note: the docs say a shared or organisation-wide secret should use an API key, since an OAuth token is tied to the person who generated it.

Terms. VERIFIED at https://code.claude.com/docs/en/legal-and-compliance:
- OAuth is "intended exclusively for purchasers of ... subscription plans and is designed to support ordinary use of Claude Code and other native Anthropic applications."
- Developers building products or services on Claude, including through the Agent SDK, "should use API key authentication". Third parties may not route requests through Free, Pro, Max or Ultra credentials on behalf of their users.
- "Advertised usage limits for Pro, Max, and Ultra plans assume ordinary, individual usage of Claude Code and the Agent SDK."
- The same page allows an end user to sign in to the unmodified Claude Code binary with their own subscription. Anthropic "may take measures to enforce ... without prior notice".

My reading (judgment, not legal advice):
- A solo owner running the unmodified `claude` CLI or the official Action, with their own token, on their own private repo, once a week, to make their own videos fits the documented CI use. The risk is low and not zero.
- Two things push toward the gray zone. First, a YouTube channel is arguably a product or service, and the policy text prefers API keys for that. Second, `claude -p` is the Agent SDK. Keep volume small, use the unmodified binary, and never share the token or the Action with others.
- REPORTED: Anthropic tightened its stance on third-party harnesses using subscription OAuth in February 2026. https://www.theregister.com/2026/02/20/anthropic_clarifies_ban_third_party_claude_access/ That targets third-party tools, not the official CLI or Action.

Usage limits. REPORTED, from the Claude Help Center article https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan:
- A planned June 15 2026 split (separate Agent SDK credit) was paused. "Claude Agent SDK, `claude -p`, and third-party app usage still draw from your subscription limits."
- A later note says Max, Ultra and Team plans include monthly API credits that apply only when run with an API key from a linked Console org. Subscription login still draws from subscription limits.
- Subscription limits use a rolling 5-hour window plus a weekly window. https://code.claude.com/docs/en/costs
- One 3k-word script run is a few percent of a 5-hour window on Pro at most (my estimate). A weekly run is negligible, unless the owner has heavy interactive use that day. If the limit is hit, the job fails and should fall back to Gemini.

Setup steps:
1. Locally, run `claude setup-token`, approve in the browser, and copy the printed token. It is not saved anywhere.
2. In the repo, go to Settings, Secrets and variables, Actions, and add the secret `CLAUDE_CODE_OAUTH_TOKEN`.
3. Option A, the Action: install the Claude GitHub App (Contents, Issues and PR read/write) or use `/install-github-app`. The GitHub App is needed for the default auth, and `id-token: write` is required for that path. Use:
   ```yaml
   - uses: anthropics/claude-code-action@v1
     with:
       claude_code_oauth_token: ${{ secrets.CLAUDE_CODE_OAUTH_TOKEN }}
       prompt: "..."
       claude_args: "--model claude-sonnet-5 --max-turns 3"
   ```
4. Option B, the CLI directly. This avoids the GitHub App and is simpler for a pure text-in/text-out job:
   ```yaml
   - run: npm i -g @anthropic-ai/claude-code
   - run: |
       claude -p "$(cat prompt.txt)" --output-format json --json-schema "$(cat schema.json)" --model claude-sonnet-5 --max-turns 1 > out.json
     env:
       CLAUDE_CODE_OAUTH_TOKEN: ${{ secrets.CLAUDE_CODE_OAUTH_TOKEN }}
   ```
   Do not pass `--bare` (it ignores the OAuth token). Read `.structured_output` from the JSON. `--json-schema` is documented at https://code.claude.com/docs/en/headless. In CI, `claude -p` starts in Manual permission mode, so give it no tools and nothing needs approval. Model names are from the docs examples (claude-sonnet-5, claude-opus-5-5). Confirm the available names with `claude --help` or `/model`.
5. The token expires after one year. Calendar a renewal. Make the pipeline fall back to Gemini on auth errors.
6. GitHub caveat: scheduled workflows run only from the default branch, and the action rejects a scheduled run if the user who last changed the cron is a bot (add `allowed_bots` if needed).

## 4. Other free tiers usable from CI (all REPORTED, aggregator data; limits change monthly)

| Provider | Free state | Notes |
|---|---|---|
| Groq | 30 RPM, 1,000 RPD, about 200k tokens/day per model, about 8k TPM on gpt-oss-120b. Llama removed from the free plan | The 8k TPM cap makes an 8k prompt tight. 131k context. Sources: https://klymentiev.com/blog/groq-pricing, https://plugsky.com/articles/free-groq-api-limits |
| OpenRouter | `:free` models: 20 RPM, 50 RPD (1,000 RPD after buying $10 credit) | Roster churns weekly. Candidates seen: Gemma 4 31B, Nemotron 3 Ultra 550B, others. Free endpoints may log prompts. Sources: https://www.requesty.ai/blog/openrouter-free-models, https://meetglow.ai/openrouter/free-models |
| Cerebras | Conflicting: card-required trial since July 2026, or $5 credit for 30 days | Do not rely on it. Source: https://plugsky.com/free-llm-api |
| Cloudflare Workers AI | 10,000 neurons/day free | Small models mostly. Fine as a last resort |
| Mistral | Free "Experiment" tier exists, with no published daily numbers that I could find | Training on your data may be a condition. Check |
| NVIDIA NIM | No-card dev tier mentioned, no numbers found | Check build.nvidia.com |
| Gemma 4 via the Gemini API | About 14,400 RPD, 30 RPM (REPORTED) | Best free quota. Quality is below Gemini Flash for long-form |

For 1,200-word narration the best free open options are Gemma 4 31B (Gemini API or OpenRouter) and the OpenRouter Nemotron or gpt-oss-120b (Groq). None of these was benchmarked here. Weekly volume (about 4 calls) is far below every daily limit, so quota is not the issue. Availability and quality drift are.

## 5. Quality practices for few calls

Call plan, 4 to 5 calls per video, all small:
1. Outline (cheap model, JSON schema): thesis, hook, 5-6 beats, claim to source mapping. Input about 7k tokens, output about 600.
2. Draft (strong model): writes the script from the outline and sources, with each factual sentence tagged to a quoted source claim. Output 2-3k.
3. Fact-check (a different model family from the writer): given the script and the sources, list unsupported or exaggerated claims with the exact sentence. Output about 500. A deterministic check (the quote string must appear in the source text) should run in code first. This is free and catches most fabrication.
4. Rewrite (writer): fix only the flagged sentences and tighten the style against the playbook. Optional if step 3 returns nothing.
5. Policy check (cheapest model): the existing call.
Practices that help:
- Use a `systemInstruction` or system prompt for the playbook and voice rules, and put the sources in the user message.
- Use a JSON schema with `quote` and `source_id` fields. Verify quotes by substring match in code.
- Give a word target per section so the length retry becomes rare.
- Different model families for writer and checker reduce correlated blind spots.
- Keep temperature around 0.7 for the draft and 0 for checks.
- Put hard facts (numbers, dates, names) in a fact list with sources, and instruct "no fact outside the list".
Estimated calls per video: 4 normal, 6 worst case. Roughly 25-35k tokens in total.

## 6. Recommended $0 stack

Primary writer (draft and rewrite): Claude Sonnet via `claude -p` with `CLAUDE_CODE_OAUTH_TOKEN`, using the owner's subscription, once per week, 2 calls (draft, rewrite).
- Why: best long-form prose and instruction-following available at $0 marginal cost to the owner, and the usage is tiny.
- ToS risk: low to moderate (section 3). Keep the unmodified CLI, no sharing, one owner. If the owner is uncomfortable, skip this layer. The pipeline still works on Gemini alone.

Fallback chain (draft): Gemini 3.5 Flash if it still has free quota (20 RPD is plenty for 4 calls/week), then Gemini Flash-Lite pinned to an explicit model ID (500 RPD), then Gemma 4 31B on the Gemini API, then an OpenRouter `:free` model, then Groq gpt-oss-120b (watch the 8k TPM). Catch auth, 429 and 5xx errors, and catch an empty or schema-invalid response, then move to the next.

Cheap checks (outline, fact-check, policy): Gemini Flash-Lite (or Flash, whichever has quota), with a JSON schema. Use a different family from the writer. When Claude writes, Gemini checks. When Gemini writes, use Gemma or Groq gpt-oss as the checker, or Claude if available. Run the deterministic quote-substring check first.

Trade-offs:
- Quality: Claude > Gemini Flash > Flash-Lite > Gemma/open free models.
- Reliability: Gemini free quotas and the `-latest` alias move without notice (the 2026 Flash cut from 250-1,500 RPD to 20 RPD shows this). Pin model IDs, log which model produced each script, and keep two or more fallbacks. The Claude token expires yearly and can hit weekly limits.
- Cost: all $0 as long as the weekly volume stays small. Do not use GitHub Models (gone) or Gemini Search grounding (not free).
- Privacy: free Gemini and OpenRouter free endpoints may use prompts for training. The inputs are public-source articles plus a playbook, so low impact.
