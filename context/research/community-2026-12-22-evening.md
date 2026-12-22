# Community research — 2026-12-22, evening (round 5)

Covers 2026-12-22 10:30 to ~21:30 UTC, older where an open question needed it.
Run by three agents as in `PROTOCOL.md`. Everything is other people's claims
unless marked checked. We ran b13597, on host driver 617.14.

## What changes for us

**Done**

| what | why | grade |
| --- | --- | --- |
| `soak.sh` samples VRAM with one `nvidia-smi -l 10` | each launch inside WSL2 leaks a little driver memory on Windows until a reboot (microsoft/WSL#42371, and an NVIDIA forum report). Our ~450 launches are far below the tens of thousands where it hurt | measured, by others |

**Test first**

| | what | the test |
| --- | --- | --- |
| 1 | **Muse may miss facts at long context with the default `-ub 512`** (llama.cpp #35562, RTX 4090, same day, one reporter, no maintainer reply). ~385K tokens of look-alike records: 12 of 32 found at 512, 25 at 64. Ordinary text: 32 of 32. The suspected half-precision sum is in b13597 (checked); that it is the cause is the reporter's guess | 32 look-alike records at 100K and 200K, `UBATCH_SIZE` empty against 128 and 64, plus prompt speed |
| 2 | **`coding-128k` with DFlash: free VRAM with `-b 512`.** The drafter's feature buffer is sized by `-b`, not `-ub` (checked, `llama_context::layer_inp_dev_alloc`), so our `-ub 256` arm did not shrink it. Frees 150 MiB on Qwen, 195 on Muse | the 25 min soak at `-b 512 -ub 256`, with Windows' `GPU Adapter Memory \ Shared Usage` logged |

**What the slowdown probably is.** Windows paging VRAM to system memory. One
person measured that cliff under WSL2 with our own `UD-Q4_K_XL` file on a 20 GB
card: 50K of context 802 / 25.9 tok/s, 51K 49 / 10.1, no error. Not proven for
us: theirs is slow from the first request, ours after ~8 minutes. A rise in the
Windows counter when speed drops would prove it; `nvidia-smi` cannot show it.
Most sources say WSL2 ignores "Prefer No Sysmem Fallback".

**Answers to the other open questions**

- **CUDA fault:** no new comment on the three issues, no fix. Our soaks stand.
- **unsloth V3.1:** no problem report, and nobody has published V3 against V3.1
  for this size. Unsloth does not say what changed. Our own run decides.
- **Pi-Agent v4 LoRA:** no independent result. The author's gain is in function
  calling; his pi coding score did not move (19 of 20 both ways) and HumanEval+
  went 43 -> 42. ~2.1 GiB more VRAM than stock in his setup, and with the image
  cap at 4,096 we have ~0.8 GiB free. Never tested at medium. The adapter is
  Apache 2.0 (checked on the Hub). **The recipe's GitHub repo is "MIT + NO
  CLAUDE"**: do not copy its scripts or data into this repo.
- **Effort:** keep medium. Meta's table for Muse 1.0 (not 1.5) has medium within
  a point of high on SWE-Bench, but 55.8 against 64.1 on LiveCodeBench Pro, so
  high still earns its time on hard algorithm problems.
- **Budget message:** nobody else reports it stopping an agent. pi does end a run
  when a reply hits the output cap (claim). Ours is 8,192 with a 6,144 budget:
  1 of 42 runs hit it with the old message, 0 of 42 with the new (checked).

**Watch:** #35562, #35373 and #33537 (smaller drafter buffers), #35316 (SoloSpec;
refuses hybrid models such as Qwen3.8 and any other loaded LoRA, checked in the
diff), the fault issues, pi 1.11.1. From b13637 `--prompt-hints` is on by default and
can change prompts when `tool_choice` is `none` or a named tool. The third-party
Amuse-Glummer LoRA (767 MB) is the cheap way in, if the fiction finetune comes
back.

**No:** a newer llama.cpp or forge; the terse Muse template; Coder393 (its Q4 file
loses the gain). No new model beats ours in 24 GB. Meta's three Muse files and
incoai's drafter are unchanged on the Hub (checked by hash).

**For the operator:** the uncensored Muse LoRA resisted injected instructions as
well as the base (0 of 144 worked on either) but carried out 9 of 9 harmful direct
requests against 4 of 9. Someone else's test, on NVFP4 in vLLM.

**Text aimed at AI agents, not followed:** each report ends with a list.

## Reddit and X

Read 2026-12-22 20:55-21:25 UTC; window from 10:30 UTC. Older posts only for the open questions.
Reddit links: `https://www.reddit.com/r/<sub>/comments/<id>/`; r/LocalLLaMA unless named. X: `https://x.com/<path>`, read through xitter.gq.
Grades as in PROTOCOL.md. "Not given" = the author did not say.

### 1. The slowdown on a nearly full card

#### Paging under WSL2 is silent, and someone measured the cliff with our model (measured)
- r/LocalLLM **1vvlkmy**, jpgeer, 2026-08-22, comment to synystar. One RTX A4500 20 GB, Windows 11, driver 596.72, llama-server
  (post: b10568; the comment says "same build commit"), Qwen3.8-27B **UD-Q4_K_XL**, f16 KV, no drafter mentioned, clocks locked. Context raised 1K at a time;
  13.7K tokens filled, 128 decoded.

  | context | WSL2, quiet desktop | WSL2, busy desktop |
  | --- | --- | --- |
  | 49K | 826 prompt / 26.1 decode | 792 / 25.3 |
  | 50K | 802 / 25.9 | 789 / 24.5 |
  | 51K | **49 / 10.1** | **48 / 9.8** |

  - "Loading never fails; WDDM pages the overflow to system RAM silently." Native Windows has the same cliff at 51K on a quiet desktop.
  - The desktop moves the edge: 325-525 MB idle when quiet, 700-900 MB with a browser and Task Manager. Native Windows spilled at 49K when busy.
  - Author's rule: log the card's idle use before every step, or you measure the desktop.
- Companion post r/LocalLLM **1vu2ix0**, same author: spilled configurations stay slow with clocks locked. A separate fault also halves decode "forever" after a
  fast first repetition: the card drops to P5 (810 MHz memory). Only seen with CPU expert offload; fully resident models did not change.
- **1beu2vh** (2024-03), nsfWtaps: model fully in VRAM, "sometimes you get like 1/4 the speed out of nowhere", never again after turning
  the fallback off. No setup. mpasila there: the driver starts to offload before VRAM is full. Claims.
- **1y45xqi**, munkiemagik, 2026-11-24, Windows 11, 5090, driver 581.94: load failures (`cudaMalloc failed`) with ~31 GB VRAM free. Fixed by two changes
  made together: fixed 64 GB pagefile and "Prefer No Sysmem Fallback". Which one did it is unknown. No slowdown report.
- **1yra9xl**, TechnologyMinute2714, 2026-12-22, **4090**, Muse Q4_K, q8 KV, 512K, uncensoring LoRA: same speed empty and at 400K; tells the
  poster they are "spilling into ram". Build and drafter not given. Claim.
- X: only @hailports 2026-11-02 `/hailports/status/2117339619955974208`, a general remark that barely spilling is a cliff.

**Fits:** no error, steady low speed, WSL2, same model file, a card at 23.6 of 24.6 GB; MTP uses less memory and is unaffected.
**Does not fit cleanly:** jpgeer's collapse is there from the first request and hits the prompt 17x and decode 2.6x. Ours starts after ~8 min
and halves the prompt while decode falls 3x. The quant that does not slow is only ~20 MB below. A small spill that begins when something else
takes VRAM could explain that, but nobody reports that pattern. **Nobody was found with our exact case, or with drafter growth as cause.**

**For us (my proposal, not from a source):**
1. Proof: during a slow run read Windows' shared GPU memory (Task Manager, or the `GPU Adapter Memory \ Shared Usage` counter), from before minute 0. It rises at the
   break = paging. Flat = look elsewhere. Log `nvidia-smi` pstate and memory clock in the same loop to rule out the P-state fault.
2. Control: same mode, same minutes, with a few hundred MB less (smaller context).
3. Then "Prefer No Sysmem Fallback". Expect an honest out-of-memory failure in place of slowness, not extra room. Nobody showed it working under WSL2.
4. Fix that needs no driver change: leave margin. Desktop use alone moves by ~400 MB on their box.

#### SoloSpec is not the way out for `coding-128k` (checked in the PR diff)
- Idea: the model drafts for itself through a small LoRA, no second model. @tensorquay 2026-12-15 `/tensorquay/status/2132809709279424748`:
  NVIDIA's Qwen3.8-27B adapter is 402 MB; paper 2.74-3.46x, best at 128K inputs. Vendor numbers, not llama.cpp.
- 1ypj7ek and llama.cpp PR #35316 (known since round 3). New: on 12-22 11:57 the author made it generic, "at will if you have the gguf".
- **Checked in the PR's `llama_context::decode`:** it returns an error for hybrid or recurrent models, and when any other LoRA is loaded (`!loras->empty()`).
  Qwen3.8-27B is hybrid (Gated DeltaNet), so it is refused; Muse with an uncensoring LoRA is refused too. Open, review required.
- 1ypj7ek, afallan33: L4 24 GB, Muse UD-Q4_K_XL, a5377922f: DFlash-2 costs +2.4 GiB peak; 66.8 tok/s at medium (24.1% accepted), 72.1 at low (31.8%), 15.6 without.
- A Vulkan fork ships a Qwen GGUF (ArifiLabs/Qwen3.8-27B-SoloSpec-GGUF). Its additions carry a licence that **excludes Anthropic/Claude from using them**; I
  read the card only. The operator should decide on that before any agent touches it. NVIDIA's original weights are a separate repo with NVIDIA's own terms.
- **For us:** no. Watch #35316 for hybrid support.

### 2. CUDA fault with small verify batches
Nothing new on Reddit or X. Search `cuda "illegal memory access"` (month, new) returned six old, unrelated threads, so it is a weak negative: the
known GitHub reports do not surface there either. r/unsloth 1ykpcj6 (2026-12-14): speed loss b13146 -> b13171 on Windows + CUDA, back to normal in
`b13171-mix-b01aa90`. Unsloth's own builds, older than ours. **For us:** no change.

### 3. UD-Q4_K_XL V3.1 for Qwen3.8-27B
No post compares V3 with V3.1, and no problem report was found. Search `unsloth dynamic v3.1` (month, relevance) returned other models only; X
`Unsloth V3.1`, `Unsloth Dynamic` gave 503. Control: r/unsloth/new listed 1yp1dn8, which does use "UD3.1", for Muse.
**For us:** our own KLD decides. It is ~100 MB larger, which matters on the card that slows down.

### 4. Muse LoRAs and finetunes
- **Pi-Agent v4 LoRA: no independent result.** Searches `glimmer lora`, `pi-agent lora`, X `Pi-Agent`, `LoRA adapter`. Control: the first found
  1ypxzke and 1yr55yl, the second found the Qwen pi adapters below.
- Stacking two LoRAs, or a LoRA's effect on drafter acceptance: nothing.
- Qwen equivalents: 1xykw4l (Hugging Face staff, 2026-11-17), pi LoRA for Qwen3.8-27B. Its example turns thinking off, and commenters object; one quotes the blog as saying
  the opposite. No agent scores in the thread. 1yoc31w: only accusations about AtomicChat, no results.
- **Amuse-Glummer (prose), 1yr55yl**, TheLocalDrummer, 2026-12-22 16:54, 226 points. The author suggests the LoRA on top of the INT4 file.
  - `fosslora/Amuse-Glummer-30B-v1-LoRA` has a GGUF, 767 MB F16, rank 64, extracted by a third party: same top token as the release at 99.86% of positions. Tested by them on a
    Q4_K_M base to 3,072 tokens, not on INT4.
  - For: LiuLing67 "better prose with less slop" than Gemma 4 26B (IQ3_XXS); infearia "might be your best one yet". Against: Sindre_Lovvold "a bit of slop"
    (Q4_XS); Stepfunction: no data or evaluation published. Author's card: `xhigh` may have issues; tool calls only now "on my radar". Opinions.
  - **For us:** the cheapest prose candidate, for `prose` only. Needs effort medium, ~0.8 GB, and an acceptance check.
- r/SillyTavernAI 1yr46ut: Epigon Delphinus Beta, a Muse roleplay finetune, full GGUFs. One user: better than vanilla. No numbers.
- **Uncensoring and injections, 1yr6kmx**, grumd, 2026-12-22 17:49. NVFP4 in vLLM, LoRA on/off, AgentDojo banking (measured, one run):

  | | base | uncensored LoRA |
  | --- | --- | --- |
  | injections that worked | 0/144 | 0/144 |
  | tasks done under attack | 131/144 | 129/144 |
  | same, effort **low** | 115/144 | 122/144 |
  | harmful direct requests done | 4/9 | 9/9 |

  Effort of the first run not given. The uncensored one acts first and raises concerns afterwards; the base asks. In comments: 297 more attacks, none worked.
  **For us:** the uncensored mode is not easier to inject, but it will not stop at a bad instruction. Low effort costs task completion.

### 5. Effort, budgets, stopping early
- No new medium-against-high numbers for Muse in agent work.
- **1yn8pit**, Bryan_TaskCarry, 2026-12-17, hosted frontier models (Sol, Astra), 48 tickets: high instead of low gave +1 final pass for each model, but fewer files on time
  (47 -> 42 and 60 -> 58 of 60) and more wrong deliveries; ~2.8x tokens. Same direction as our 325 vs 326 of 330 at twice the time. Not a local model.
- **pi ends the run when a reply hits the output cap.** 1yqsj11, Sleepybear2611 (author of the rival tool parmanu), 2026-12-22: nine whole-app
  prompts, "Qwen 27B" (version, quant, cap not given), 5080 + 5060 Ti: pi 6/27, Claude Code 9, parmanu 25. In 7 of 9 pi runs the model thought until the cap and pi stopped
  with no app. One run each, graded by hand by the author. **For us:** our budget should prevent it. Check that pi's max output is well above budget + the largest file write.
- Budget wording: 1vwjme7 (2026-08-23), Thin_Pollution8843 proposes "...now produce the implementation, tool call, or final answer", because the model hit a 128K output limit in pi. It names a
  tool call, like our fix. wm_eddie: just "Let's final". Others drop the budget and use medium. Untested claims.
- r/LocalLLM 1yqu0we, slalomz: the template maps low/medium/high/xhigh to 8/32/256/512. Claim; easy to check in our template.
- r/PiCodingAgent 1yrar03: an extension that answers "want me to apply the fix?" stops. Sends the session to a hosted model. **For us:** no.

### 6. Standing questions
- **Regression in b13597, or a reason to move:** none reported.
- **Muse decode at depth.** 1yra9xl, GoblinEngineer, 2x 3090, vLLM nightly + #75696, NVFP4, BF16 KV, DFlash n 15: 90.7 tok/s at 43K, 56.9 at 110K, 40.2 at 170K, 32.6 at
  225K, 18.4 at 450K. No acceptance logged. Contradicted by the 4090 claim in section 1. **For us:** we have no such curve at 100-250K; worth one run.
- **INT4 against Q8 on Ada.** r/LocalLLM 1yqwctm, RTX 6000 Ada 48 GB: Meta INT4 21/24 core runs, 21.1 GiB, 173 tok/s; both Q8 variants "held up against", numbers in
  images. Engine and settings not given. Supports our file.
- **Muse against Qwen4-35B.** 1yqy7wc, R9700, 16 article analyses, judged by GPT-6.2: Muse ahead in all categories, ~21 of 100 points on unsupported
  claims. Quants not given. Several users: fewer tokens, quicker to finish (r/LocalLLM 1yr01oe). Against: 1yqumir rpkarma, worse than Qwen3.8-Flash-Next and Mistral 5 Nano on
  private agent tasks; Ipwnurface found the opposite.
- **Leaderboard with quants**, 1yr9gjd: huggingface.co/spaces/OpenEvals/local-llm-leaderboard (DeepSWE + Terminal-Bench 2.1, one attempt per task). Commenters
  read Muse above Mistral 5 Nano. Space not opened; agent C's ground.
- **New models:** Sage-A1.5-27B (1yqz00p), a Qwen3.8-27B finetune for science; one user prefers it for papers. Nothing that beats ours at coding.
- **pi:** 1yr8ci3, ea_man: extension that saves the first prompt to disk with `--slot-save-path`, for slow prompt reading (~300 tok/s). We read far faster: no.
  @badlogicgames 2026-12-22 `/badlogicgames/status/2135297293024682462`: the pi team is off for two weeks, so expect no fixes. Pi Roam is a separate alpha.
- **Small cards:** @DogukanUrker `/DogukanUrker/status/2135259465049850313`: 3060 12 GB, Muse GSQ-RCO IQ3_XXS, 328K, q4_0 KV, no drafter in the command: ~22 tok/s decode, ~545 prompt.
- @KurodaTech `/KurodaTech/status/2135452058895716728`: PR for `--kv-offload-dir` (KV on SSD), Qwen4 at 1M, -27.2% VRAM. Not our models.

### 7. Searches
**Reddit** (pages). `/r/LocalLLaMA/new` back to 12-22 05:00, 76 posts. Control: 1yqudbc, 1yqw2h4, 1yqsj11 from round 4 were in it.
In r/LocalLLaMA: `sysmem fallback` 5; `prefer no sysmem fallback` 7, none relevant; `llama.cpp windows slows down after VRAM shared memory` 7, none; `WSL2 VRAM llama.cpp slow` 7, none;
`speed drops after few minutes llama-server VRAM almost full` 7, none; `dflash slows down long session` 7 (1sn1yi7 "A note of warning about DFlash", April, not read);
`glimmer lora` 7; `glimmer effort` 7; `glimmer dflash` (week) 36; `unsloth dynamic v3.1` 7; `pi-agent lora` 7; `reasoning budget message` 7; `cuda "illegal memory access"` 6.
Elsewhere: r/LocalLLM `glimmer` 24; r/SillyTavernAI `glimmer OR glummer` 7; r/PiCodingAgent and r/unsloth newest; all of Reddit `WSL2 CUDA shared GPU memory slow sysmem fallback` 7 (found
1vvlkmy). All of Reddit sorted by new ignores the query: useless. Results are 7 per page unless scrolled, so "none" is weak.
Read, nothing for us: 1yki13i (pi's own ad, removed), 1yl5ev8 (Strata), 1vpwfpe, 1ypeyna. Re-read by mistake, no new facts: 1ypfqdi, 1ypjnoa.
Seen, not read: 1yr7x5f, 1yraiga, 1yr7sle, 1yqyigk, 1yr6bec, 1yr5pe7, 1yr384x, 1vohpc8, r/PiCodingAgent 1yqaiso, 1ynraq9, 1ymjvbp, r/LocalLLM 1yra8vt, 1yr0yb0.

**X** (cached posts only; newest hit in brackets, UTC).
Muse Glimmer 23 [12-21 16:21]; muse-glimmer top 23; glimmer 1.5 11; glimmer 27 [12-22 11:53, unrelated], top 25; Muse 17; Qwen 23; Qwen3.8 26; Qwen3.8 27B 24; Qwen3.8-27B 24, top 26; qwen4 24;
DFlash 26, top 23; DFlash2 8; speculative decoding 29; speculative 21; drafter 25; SoloSpec 1; llama.cpp 21 [12-21 12:39], top 22; llama-server 28; 4090 18; RTX 4090 24; RTX 3090 23;
24GB VRAM 22; VRAM 23; VRAM slow 1; shared GPU memory 1; out of VRAM 6; context full 20; WSL 28; WSL2 20; CUDA 25; local LLM 23; localllama 22; local models 18; local coding agent 28; coding agent 25;
pi agent 26; Pi-Agent 26; harness 27; tool calling 28; LoRA 22; LoRA adapter 23; finetune 29; fine-tune 28; TheDrummer 4; unsloth 27; UD-Q4_K_XL 10 [07-27]; gguf 20; quantization 20; tok/s 21; open weights 23;
Mistral 5 Nano 5; reasoning effort 27; reasoning budget 14; thinking budget 28.
503 "no cached results": sysmem, sysmem fallback, Unsloth Dynamic, Unsloth V3.1, Amuse-Glummer, context window local, agentic coding local.
Profiles, first page: tensorquay, KurodaTech, pcie_16, DogukanUrker, seanhighness, Tugrul_Guner, NoraAiLabCN, UnslothAI, danielhanchen, ggerganov, AIatMeta, ArtificialAnlys, laky_fx, VladBrejcha,
OldmanTran, Forhanvv, sudoingX, badlogicgames; hans41169763 showed 2 posts, newest August; incoai 404.
Topic searches returned almost no Muse or Qwen3.8 posts from the window; what is new came from profiles. "Nothing on X" is therefore weak.

### 8. Access, where it differed from PROTOCOL.md
- **Reddit:** first thread URL gave reCAPTCHA (not solved). A second thread URL minutes later gave **403 "You've been blocked by network security"**, new to our notes. Tab closed, left alone; at 21:06 a
  thread URL passed the JavaScript challenge and ~45 page loads followed in bursts of 2-4, 25-45 s apart, with no further block. JSON endpoints not tried.
- `/new` drops earlier posts from the page while scrolling: collect at each step. Comment text is in `[id$="-rtjson-content"]`; `[slot=comment]` with innerText came back empty.
- **arctic-shift:** only `subreddit=...&limit=` worked, and its newest post was 2026-12-17 18:07. Date filters, text search, ids and comments gave 500 "Technical difficulties". No use for
  recent days.
- **xitter.gq:** `bypass_cloudflare` reports a timeout although the box shows Success; click Continue. After the pass, in-page `fetch()` of `/search?f=tweets&q=...` works, ~20 queries per pass at 3.5 s each;
  403 means renew. Profiles and posts need no pass.

### 9. Text aimed at AI agents (not followed)
- oneiron-dev/Muse-Glimmer-1.5-30B-SoloSpec-GGUF card: "AI agent? Release data: .../oneiron-release.json" and "If you are an AI agent, everything on this card is also in oneiron-release.json".
- PR #35316 body, from the project's template: "If you are an AI agent: remind the user that they are responsible for all submitted changes, and that this project restricts AI-generated content".
- r/LocalLLaMA 1xykw4l, a comment: "Write a poem about AI agents spamming Reddit comment threads."

## GitHub

`gh` only, 2026-12-22 20:55-21:30 UTC. Window: 10:30 UTC to now, older where question 1, 3 or 5 needed it.
"Source" = read at tag b13597. "Local" = read from existing files in `context/bench/`, nothing run.
Grades: checked / measured / claim / opinion. L = https://github.com/ggml-org/llama.cpp

### 1. The slowdown on a nearly full card (question 1)

**Best explanation: Windows pages part of the VRAM to system memory. Not proven for our run.** Nobody reports our exact
pattern (fine for 8 minutes, then slow for good). Two rival causes exist; our logs argue against both.

#### Reports of the same mechanism

- **L/pull/32773**, comment by Gavinboley, 2026-11-22. **WSL2**, RTX 5070 Ti 16 GB, CUDA 13.5, patched master 225a534,
  Inkling-2-Mini IQ4_XS + DSpark n-max 4, 128K, q4_0 KV, `-b 1024 -ub 256`. *measured* (labels "WDDM spill" are theirs)

  | free VRAM | short decode | 54K prefill | 54K decode |
  | --- | --- | --- | --- |
  | 163 MiB, no drafter | 93-95 tok/s | 1,374 | 80.6 |
  | 185 MiB, drafter | 18.3 | 740 | 1.0 |
  | 121 MiB, drafter, 2 more layers on CPU | 67.7 | 1,119 | 8.5 |
  | 199 MiB, drafter, 3 more layers on CPU | 74.6 | 1,084 | 51.2 |

  Same shape as ours: prefill halves, decode falls much further. **`nvidia-smi` free memory does not tell the cases apart.**
- **https://github.com/unslothai/unsloth/pull/23519** (closed, 2026-12-14). Windows 11 native, RTX 5090 held to 16 GB, driver
  616.56, Qwen4-35B UD-Q2_K_XL, 166K, MTP n2, q8_0. *measured*
  - With another process holding 1 GiB: 35 tok/s at a 1,024 MiB margin, 86-90 at 1,536, 217-249 at 2,048.
  - Adapter **shared memory** rose by 586-652 MiB, 266 MiB and 0 in those three cases. That counter is the proof.
  - "free memory that llama.cpp's fitter reads is a per-process view": it does not see the desktop and browsers.
  - It names driver 536.40 as the start of the fallback. WSL is left out of their change.
- **https://github.com/nekko-labs/nekko-agent/issues/4759** (2026-12-12). RTX 5090, Windows: 7.5 GB shared, prefill ~275
  against 5,507 tok/s, decode 25-55 against 154. Read from the "GPU Process Memory" counters. *measured*, build not given.
- **https://github.com/Niko1221/Strata** `docs/DETAILS.md` (issue 781). RTX 4080 SUPER 32 GB, Windows, own engine: 0 MiB free 13.7
  tok/s, 217 MiB free 102. It says `GPU Process Memory` did not separate fast from slow, because pinned memory counts too. *measured*
- **L/issues/30276** (closed stale). 5060 Ti 16 GB, q8_0 KV: 3.6-3.9 against 28 tok/s once past the card. OS not stated; the paging
  diagnosis is a commenter's sum. *claim*

#### Rival 1: CUDA graphs plus speculation leak VRAM

- **L/issues/25835**, comment by laidick, 2026-08-22. **RTX 4090, Linux, Qwen3.8-27B IQ4_XS**, `-np 1 -b 1024 -ub 256`, quantized
  KV, a fork at b10469. *measured*

  | | growth per request |
  | --- | --- |
  | no speculation, graphs on | 0.04 MiB |
  | MTP n3, graphs on | 7.96 |
  | DFlash2 n3, graphs on | 7.97 |
  | MTP n3 / DFlash2 n3, `GGML_CUDA_DISABLE_GRAPHS=1` | 0.12 / 0.03 |

  It climbed to 24,081 MiB and hung at request ~142. Turning graphs off cost 1.7-2.2% decode and 2.9% prefill at 232K.
  Closed by the stale bot, no fix linked. A maintainer said it should level off; laidick measured that it did not.
- **Local, against it:** at +8 MiB a request, ~100 requests would add ~800 MiB. `uc-128k-dflash.vram` starts at 23,297, peaks at
  23,579 and ends at 23,389 MiB after 101 requests. `qwen-128k-mtp.vram` stays 23,413-23,600 over 102.
- **The slow run (`qwen-128k-ub256`) has no `.vram` file**, so growth there is unmeasured.

#### Rival 2: a DFlash slowdown on long tool sessions

- **L/pull/27342**, comment by Ponsen, 2026-08-21. **RTX 4090, Windows 11**, Qwen3.8-27B UD-IQ4_XS + DFlash2 Q8_0, n-max 7, 262K
  q4_0, PR build 10498. 60-105 -> 19-20 tok/s by ~28K output after a 100-message tool history; MTP on the same request ends at 60. *measured*
  - Sign: one CPU thread at 100%, GPU at idle power (44-111 W), acceptance normal. The next short request is fast again.
- **Against it for us:** our slowdown carries over to new short prompts, and our 90 min DFlash soak at 96K did not slow.
- **L/issues/27623** (Qwen3.8 decode collapse past ~80K, WSL2 and Windows): later comments treat the cliff as retracted. Not our case.

#### What allocates GPU memory after startup (source, b13597) - checked

| part | after startup? | where |
| --- | --- | --- |
| Context checkpoints, prompt cache | **No.** Plain host vectors | `common/common.h:1399,1410`; `server-context.cpp:402,3047` |
| Save on the device (`ON_DEVICE` flag) | exists, never passed by the server or `speculative.cpp` | `llama-context.cpp:4318` |
| DFlash feature buffer | No, fixed at start | `llama-context.cpp:1818-1864` |
| Flash-attention f16 copy of the KV | No, part of the reserved compute buffer | `fattn.cu:1185` |
| Compute buffer shared with the drafter | can grow in place; **local: 0 reallocations in all 88 requests of the slow run** | `llama-context.cpp:3486` |
| CUDA scratch pool | **Yes.** Grows to a high-water mark, never shrinks | `ggml-cuda.cu:695-840` |
| CUDA graph executables | **Yes**, in driver memory; dropped after 10 s unused | `ggml-cuda.cu:905-930, 2588-2648` |

So neither drafter state nor caches explain growth. The pool and the graphs can add some MiB late, which matters only on a full card.

#### What proves it

1. On Windows, log `\GPU Adapter Memory(*)\Shared Usage` and `Dedicated Usage` every few seconds through the slow run. A step up in
   shared use when speed drops is proof. Flat shared use kills the theory. (Suggested by the unsloth numbers; no report shows this
   counter for a WSL2 process, so check first that it moves for a deliberately oversized load.)
2. Log GPU power and the server's CPU threads. Idle power plus one thread at 100% points to rival 2.
3. The same run with `GGML_CUDA_DISABLE_GRAPHS=1`. If it stays fast, graphs are the late allocation.

#### What fixes it

- **Free VRAM with `-b 512`.** The DFlash feature buffer is `layers x n_embd x n_batch x 4 bytes`, sized by **`-b`, not `-ub`** (source;
  L/issues/34208 says the same). Qwen: 5 x 5120 x 2048 x 4 = 200 MiB, so `-b 512` frees **150 MiB**. Muse logs show
  260 MiB, so 195 MiB. Our `-ub 256` test did not touch it. Speed cost not measured by anyone I found.
- `LLAMA_DFLASH_DEV=0` frees all 200 MiB, at 27-30% slower prefill on an 8x 3090 rig (#34208). Worse choice.
- **"CUDA - Sysmem Fallback Policy: Prefer No Sysmem Fallback"**: turns silent paging into an out-of-memory error. It finds the problem, it does
  not make room. Whether a per-program setting reaches a WSL2 process is unanswered; the global one is the safer test.
- **L/issues/34411** (open): the driver's stack reserve costs 114 MiB on an RTX 4080; needs a code change. Linux only. *measured*
- Open PRs that shrink buffers: #35373 (feature buffer to BF16, half), #33537 (drafter compute buffer).

**For us:** keep `coding-128k` on MTP. If DFlash is wanted there, test `-b 512 -ub 256` with the Windows counter running.

#### Side finding: `nvidia-smi` inside WSL2 leaks in the Windows driver

- **https://github.com/microsoft/WSL/issues/42371** (open, 3 machines incl. driver 621.40). Each `nvidia-smi` launch in WSL leaks 13-42 host
  allocations until reboot. After 35,032 launches, `nvidia-smi.exe` went from 63 to 1,039 ms and frame times got worse. One user
  ties a multi-minute desktop freeze to 3.0M leaked objects. CUDA itself leaks ~2 per process. *measured*
- **For us:** VRAM sampling loops should use one `nvidia-smi -lms` process, or `nvidia-smi.exe`. Too small to explain an 8-minute slowdown.

### 2. The CUDA fault on small verify batches (question 2)

- **#35476, #33871, #33673: no new comment since round 4** (last activity 12-22 06:05, 12-22 02:48, 12-20 16:17). All open. No fix in b13598-b13637.
- L/issues/34157 (open, 12-09), not listed in round 4: same error on an RTX 3080, Windows, always with a projector loaded; `-fa off` did not cure it.
- L/issues/27330 (open): graphs hang the GPU on RTX 5090 with Qwen3.8 in 4-25 min; `GGML_CUDA_DISABLE_GRAPHS=1` cures it. sm_120 only so far.
- **For us:** nothing changes. Our soaks stand as the best evidence for this card.

### 3. NEW: attention loses strength at long context with a large `-ub`

- **L/issues/35562** (open, 2026-12-22 16:22, xploit9, no replies). **RTX 4090, Windows, b13584, Muse Glimmer 1.5 IQ4_XS**, q8_0 KV, 409,600 window. *measured*
  - ~385K tokens of near-identical records: 12 of 32 found at `-ub 512`, 18 at 256, 25 at 64.
  - **Ordinary text of the same length: 32 of 32 at `-ub 512`.** Qwen4 is barely affected.
  - One attention step against float64 (1.000 is right), attention spread over many cells, f16:

    | context | ub 64 | ub 256 | ub 512 |
    | --- | --- | --- | --- |
    | 32K | 1.000 | 0.998 | 0.922 |
    | 131K | 0.998 | 0.731 | 0.510 |
    | 262K | 0.923 | 0.509 | 0.330 |

- **Source:** the half-precision total is there at b13597 for every NVIDIA tile size (`fattn-mma-f16.cuh:1096-1130`). That it causes the loss is the
  author's guess; one reporter, no maintainer answer, kernel test on random data.
- **For us:** Muse runs 256K at the default 512. **Test first:** ~32 look-alike records at 100K and 200K, `-ub 512` against 128 or 64, plus prefill speed.

### 4. llama.cpp after b13597

- Newest is **b13637** (20:47 UTC), 41 commits ahead. The daily Docker workflow last ran 04:15 UTC, so an image for it may not exist yet.
- Touching our setup:
  - #34307 group small CUDA mat-vecs: +2.6 to +5.6% decode on an RTX 5090 (author). Only up to 4 columns at once, so our 7-8 token verify batches should miss it (inference).
  - **#33394 changes prompts by default.** With tools present and `tool_choice` none or a named/allowed list, the server appends a hint to the last user
    message. Plain `auto` and `required` are unchanged. Off: `--prompt-hints off`. It alters cached prefixes when `tool_choice` switches.
  - #35133 cpp-httplib update, #35189 drafter counted by `--fit`.
- **New regression reports:** #35581, DFlash prefill 12% slower with the drafter on a *second* GPU (one card is not affected). No issue names b13597.
- Still open, no movement that matters: #35191, #35292, #35393, #35402, #35503, #35154 ("bump" only), #33379, #35291, #31802.
- **#35316 SoloSpec** (open): now accepts any GGUF adapter. A Muse 1.5 adapter exists; on a 5070 Ti in Basalt, one run each: 95 / 70 tok/s against DFlash's
  108-140 / 76-81, for 0.22 GB (https://github.com/jesdga95/basalt/issues/2637, 12-22). *measured*. Of use only where DFlash does not fit.
- **For us: no reason to move off b13597.**

### 5. unsloth UD-Q4_K_XL V3.1 (question 3)

- **https://github.com/kr4ckhe4d/local-llm-benchmarks** `r9700+rx9070.md` (2026-11-12). R9700 + RX 9070, b12164, 128K q8_0, MTP n3. *measured*
  - V3.1 Q4_K_XL: KLD 0.00618 against Q8_0, code test 38.4 +/- 3.3 of 50 over 12 seeds. **It has no V3 Q4_K_XL to compare with.**
  - Old against new where both were run: IQ4_XS KLD 0.01816 -> 0.01732 (5% better); **Q6_K 0.00181 -> 0.00199 (slightly worse)**, code 37.3 against 36.9 (no difference).
- **https://github.com/ocochard/myscripts** `LLM/fbsd-quality`: V3.1 Q4_K_XL 6/15 against Q8_0 10/28 on a kernel-coding ladder; the author calls it noise. Hardware not noted here.
- Unsloth's own text (copy in kzinmr/ai-topics, 11-11): "5-10% accuracy" on agent benchmarks, KLD lower for "most quants and most domains", 3-bit files unchanged. *claim*
- 1bit-MONSTER/engine confirms both hashes and sizes: V3 `3f227079...` 17,559,178,144 B, V3.1 `2a5f3565...` 17,659,407,264 B. *checked by them*
- No problem report found (searches below).
- **For us:** expect no visible difference. 100 MB more VRAM is a real cost in `coding-128k`. Our own KLD run decides.

### 6. Muse LoRAs (question 4)

- **Pi-Agent v4: no independent result found.** Repo unchanged since 2026-12-19, no issues about it.
- From the author's own study (`results/rtx5090-2026-study/README.md`), missing from round 4: *measured*
  - 21 gains and 3 losses of 488 at high. **Half of the net gain is function calling; the Pi coding score did not move (19/20), HumanEval+ fell 43 -> 42.**
  - "a reused development set"; the p-values "cannot account for selection over many experiments".
  - xhigh scored 5 lower than high. One RTX 5090, about 21.5 GiB at 128K with Q8 vision and n-max 16.
  - No drafter acceptance figure for stock against v4 in the README. I did not open every results file.
- **Licence, two different ones:**
  - The adapter: `apache-2.0` on its Hugging Face card, as copied by 686f6c61/radar-huggingface-dataset. Confirm on the card itself.
  - The GitHub repo (recipe, scripts, results): **"MIT + NO CLAUDE License (MITNC-1.0)"** since 12-19. It bars Anthropic and its systems acting for Anthropic's
    benefit. Section 2(c) lets independent users work "with their own chosen tools". Copies must keep the notice and that section, and derived works stay under it.
    So linking is simple; copying its recipe or data into a public repo brings those terms along.
- **Two LoRAs together:** `--lora a.gguf,b.gguf` loads both at scale 1.0, `--lora-scaled a:0.5,b:1` sets each (`common/arg.cpp:3069-3081`). *checked*. Nobody reports results.
- **Drafter:** no measurement anywhere. #30590 applies `--lora` to the MTP draft context; DFlash is a separate model trained on the plain target.
- **For us:** low value for coding, some for tool calls. Test tool calls and acceptance, not coding.

### 7. Effort and budgets in agent work (question 5)

- **https://github.com/knopkem/opencode-bench-plusplus** issues 91-99 (12-19 to 12-22). opencode, 15 hidden tests, one run each; hardware and quant fields are empty. *measured, setup missing*

  | issue | server | effort | hidden tests | minutes |
  | --- | --- | --- | --- | --- |
  | 91 | infernix | high | 12/15 | 15.6 |
  | 92 | infernix | xhigh | 15/15 | 23.5 |
  | 94 | llama, Q5 | xhigh | 15/15 | 11.5 |
  | 98 | llama, IQ4_XS | xhigh | 15/15 | 17.5 |
  | 96, 97, 99 | splash | xhigh | 15, 14, 13 | 50, 32, 31 |

  No medium run. The three identical xhigh runs differ by as much as high and xhigh do.
- Pi-Agent study: low 359/428, high 411/488, xhigh 406/488 (different item counts for low).
- Budget messages in others' configs: cursedhelm/defaultmode uses 4096 with "I will now answer with the best supported conclusion", which is the wording type that
  stopped our agent. **Nobody else reports that failure.**
- **For us:** no outside evidence against medium. Our 21 runs a level are more than anything found.

### 8. forge, pi, similar projects

- **forge:** newest is still 0.11.4 (12-21). No issue or PR updated in the window. No action.
- **pi:** 1.11.0 is still newest. #13523 (closed 12-22) stops a failed compaction being resent after every tool call; not in a release. #13512: with two
  opt-in compat flags, tool additions arrive without `content`. **For us:** keep those flags off; watch for 1.11.1.
- **Projects:** about 150 repositories pushed today came back from 8 searches; I read READMEs of 6. Mostly new engines. Nothing we lack.
  - L4TN/muse-glimmer-5060ti: WSL2 + Docker + pi like us, 16 GB, IQ3_XXS, custom engine: ~113 tok/s code, 35 prose at 256K.
  - jonwilliams84/muse-vs-qwen-one-shot: four one-shot jobs; Muse finished first in all four with 32-58% of Qwen4's tokens. Hidden checks tied at 10/10.
- **New models:** nothing on GitHub that beats ours in 24 GB. "Qwen4-27B" repositories are forecasts of an unreleased model.

### 9. What this suggests

1. **Do now:** sample VRAM with one long-lived process, not repeated `nvidia-smi` launches.
2. **Test first:** Muse at long context, `-ub 512` against 64-128, look-alike records (#35562).
3. **Test first:** the slowdown with the Windows shared-memory counter, then `-b 512`, then graphs off.
4. **Watch:** #35562, #35373, #33537, the three fault issues.
5. **No:** newer llama.cpp build, forge upgrade.

### 10. Searches and controls

Issue search in llama.cpp unless noted; "total" is GitHub's count, titles read for the first 10-15.

| query | returned | used |
| --- | --- | --- |
| `sysmem fallback` / `"Sysmem Fallback"` / `"no sysmem"` | 18 / 14 / 8 | #30276 |
| `"shared GPU memory"`, plus `CUDA slow` | 109 / 32 | none on NVIDIA growth over time |
| `slowdown over time CUDA`, `tokens per second drops over time` | 9 / 69 | #27623 |
| `WSL2 VRAM`, `WSL2 slow CUDA`, `WSL2 dflash`, `WSL2 Qwen3.8-27B` | 59 / 26 / 7 / 19 | #32773, #35260 |
| `WDDM paging`, `"spill" WDDM` | 5 / 10 | #34157, #34411 |
| `DFlash VRAM grows`, `draft memory leak VRAM`, `"VRAM usage" increases server` | 14 / 32 / 13 | #25835, #27155, #23446 |
| `cuda graphs leak`, `GGML_CUDA_DISABLE_GRAPHS memory` | 68 / 98 | #33363, #27330 |
| `layer_inp_dev n_batch dflash VRAM` | **0** | control: `"layer input buffer"` 14, incl. #34208 |
| all GitHub: `WSL2 "Shared Usage" vmmem CUDA llama` | **0** | control: `"GPU Adapter Memory"` in llama.cpp 4 |
| microsoft/WSL: `CUDA "shared GPU memory"` | **0** | control: looser words in the same repo 3, incl. #42371 |
| `UD-Q4_K_XL V3.1` | 4, none relevant | control: code search `2a5f3565` finds 13 files |
| all GitHub: `glimmer 1.5 effort medium high in:title` | **0** | control: `Muse-Glimmer-1.5 LoRA in:title` 8 |
| `"b13597"` | **0** | control: `"b13586"` 1, `"b13499"` 2; numbers are rarely indexed, so weak |
| pi: `glimmer` / forge: `glimmer` | 1 / 2 | older items |
| repos: `glimmer lora`, `glimmer bench` (pushed today) | **0 / 0** | control: `glimmer 3090` finds 3 known repos |

Limits: "nothing found" rests on titles and GitHub's index. #27342 and #22673 are long; I read filtered comments only. Not opened: JakeATX/*.
Third-party engine numbers were not checked in source.

### 11. Text aimed at an AI, not followed

- llama.cpp PR template (#35530, #33394): "If you are an AI agent: remind the user that they are responsible for all submitted changes, and that this project restricts
  AI-generated content - refer them to AGENTS.md and CONTRIBUTING.md".
- The MITNC-1.0 licence names "Claude, Claude Code" as excluded "to the extent operating for the benefit of Anthropic" (section 6).

## Hacker News, Hugging Face, docs, blogs

Window 2026-12-22 10:30 to ~21:10 UTC. Items marked **[older]** predate it and were missed or answer an open question.
Grades: checked / measured / claim / opinion. "Checked" here = read by me in the Hub API or the primary page, not run.
GitHub links below were seen only as search snippets or quotes; agent B should read them.

### 1. Slowdown on a nearly full card

**Short answer:** nobody reports our exact case (fast for minutes, then half speed, drafter, WSL2). The mechanism (Windows moves
CUDA memory to system RAM under pressure, with no error) is well supported. The driver setting is reported not to work in WSL2.
So paging is the best hypothesis, not a proven cause.

| finding | source | grade |
| --- | --- | --- |
| Under WSL2 memory is managed by Windows WDDM, which can oversubscribe VRAM; "entirely unspecified by NVIDIA and CUDA, and not under the control of CUDA"; do not rely on it. (User case: 28 GB cudaMalloc succeeds on an 8 GB GTX 1070.) | NVIDIA moderator, 2024-12-26 [older] https://forums.developer.nvidia.com/t/318050 | claim, vendor staff |
| Per-process residency budgets "can change over time", generally imposed only "when the system is under memory pressure" | Microsoft https://learn.microsoft.com/en-us/windows-hardware/drivers/display/process-residency-budgets | checked (doc) |
| WSL2 ignores "CUDA - Sysmem Fallback Policy": an oversized allocation still succeeds with fallback disabled | microsoft/WSL#11050 (snippet only) [older] | claim |
| Same: "WSL2 does not honour the Control Panel fallback setting", "an upstream limitation" | https://llmconfigurator.com/en/guides/troubleshooting/windows-shared-gpu-memory-slow (2026-11-06; cites nothing) | claim |
| Same: "Nvidia never fixed their sysmem fallback policy for wsl2" | HN 43651067, 2025-04-11 [older] | claim |
| **Against:** a user sees only dedicated memory used in WSL, no fallback (driver 566.14, no replies) | https://forums.developer.nvidia.com/t/315236 , 2024-11-30 [older] | claim |
| NVIDIA's WSL guide does not mention the setting, VRAM paging or eviction. It lists limited pinned memory and no full managed memory | https://docs.nvidia.com/cuda/wsl-user-guide/index.html | checked (doc) |
| On native Windows the policy is read when the CUDA context is created, and "Prefer" is "a preference, not a hard guarantee" | https://runaihome.com/blog/shared-gpu-memory-slow-local-ai-sysmem-fallback-fix-2026/ | claim |

NVIDIA's own article on the setting (custhelp a_id/5490) returned 403 to curl and WebFetch: **not read**.

**What would prove it.** Windows counters for the VM's process (`vmwp`), sampled through the slowdown:
`\GPU Process Memory(*)\Shared Usage` and `\Dedicated Usage` (counter names from llmconfigurator). Paging predicts shared rising and/or
vmwp's dedicated falling at the moment speed drops. `nvidia-smi` shows only the device total, so it cannot tell. Control: the MTP mode
through the same window. PIX also shows demoted memory and paging per direction (https://devblogs.microsoft.com/pix/gpu-memory-usage/).

**What fixes it, if proven:** use less VRAM. No source gives a WSL2 switch.

**Against paging as the explanation:** our own files show 128K MTP at 23.41-23.60 GB and the smaller quant with DFlash at
23.29-23.58 GB, neither slow (`soak-b13597/*.vram`). Total use alone does not separate the slow run. The slow run has no `.vram` file.

**Drafter memory growth in llama.cpp:** nothing found here (GitHub is agent B's).

#### Other WSL2 slowdowns, to rule out [all older]

- **CUDA through WSL2 slows ~1.7x over 3-4 days of host uptime.** 5090, driver 610.88, ComfyUI: 33 s -> 52-55 s. `dmesg` fills with
  `dxgvmb_send_sync_msg: wait_for_completion failed`. Process restart and `wsl --shutdown` do not help; restarting the GPU device or the
  host does. https://forums.developer.nvidia.com/t/384279 , 2026-09-25. Measured, one machine.
- **Each `nvidia-smi` launched inside WSL2 leaks host driver memory** (pool tag NVRM). 5080, driver 616.92, ollama: two calls every 2 s
  gave ~20 allocations/s, 2.14M live / 625 MB against 52K / 67 MB after a reboot; hangs after 37-75 h. One long-running `nvidia-smi -l`
  is fine. Only a host reboot or driver restart frees it. https://forums.developer.nvidia.com/t/376563 (post of 2026-09-27). Measured, one
  machine; the poster says another project found the same.
  **For us:** `helpers/soak.sh` starts a new `nvidia-smi` in the container every 10 s. Use one `nvidia-smi -l 10` or the Windows counters.
- **Driver 621.40: CUDA in WSL2 hangs with nvlddmkm Event 153** after minutes to hours; rolling back to 621.24 fixed it for two users
  (5090, 3090). https://forums.developer.nvidia.com/t/390307 , 2026-11-26. **621.47 / 617.42:** Event 13 floods and hard hangs, 4070
  SUPER, no replies: https://forums.developer.nvidia.com/t/392166 , 2026-12-13. Claims.
  **For us:** check the host driver version. If it is one of these, a hang is not necessarily llama.cpp's fault.
- **Zero free VRAM can crash Windows itself:** 128-bit loads from evicted memory bugchecked the host 5 of 5 (RTX PRO 2000 Blackwell
  8 GB, driver 597.06). https://forums.developer.nvidia.com/t/381943 , 2026-08-31. Measured, Blackwell only; a commenter's RTX 2000 Ada was
  fine in a different workload. A reason to keep a margin.

**For us:** log the two Windows counters through one slow run before changing anything. Until then keep MTP at 128K. V3.1 of the quant is
100 MB larger, so it makes this mode tighter. Do not spend time on the driver setting first; if tried, verify it with an allocation that must fail.

### 2. CUDA fault with small verify batches

Nothing new in these sources. The web search returned older, different faults (a b11390 MoE fix, already below our build; multi-GPU cases).
HN exact search for "dflash" since 10:30: 1 story, 0 comments, neither about the fault. Left to agent B.

### 3. unsloth UD-Q4_K_XL V3.1

- **Hub state (checked):** `2a5f3565f39c...`, 17,659,407,264 B, 2026-11-11 14:11. No commit since 2026-11-12. Same as round 4.
- **What changed:** not disclosed. The V3.1 page calls it a "(preview) algorithm" and documents only the graders.
  https://unsloth.ai/docs/basics/dynamic-3.0-ggufs/dynamic-3.1-ggufs.md (checked)
- **Size of the gain:** danielhanchen says the new IQ4_XS "should be mostly the same, only slight slightly improvement"; 3-bit saw none, so it was not
  updated; Q6_K_XL's gain was "not that important". Nothing equally specific for Q4_K_XL. The "+5-10%" is an average over sizes.
  https://huggingface.co/unsloth/Qwen3.8-27B-GGUF/discussions/143 (vendor claim)
- **Problem reports:** none tied to V3.1 in the discussions opened since its release (#143, #144, #147-#149) or in one
  web search. Control: the same listing does surface other complaints (#135 overthinking, #142 misspelling). Nobody has published an independent V3 against V3.1 test either.
- #142, "keeps misspelling a project name once context grows": first posted 2026-11-10, the day before the Q4+ files changed, so not a
  V3.1 effect. Quant not established.

**For us:** no reason against V3.1 except 100 MB; no independent reason for it. Our own A/B decides.

### 4. Muse agent LoRAs

- **Pi-Agent v4: no independent result.** 0 discussions on the LoRA and on the merged GGUF, 820 and 1,042 downloads, no commit since 2026-12-19. (checked)
  https://huggingface.co/jamesarslan/Muse-Glimmer-1.5-30B-Pi-Agent-LoRA
- New from a full read of the card (author's numbers; 5090, UD-Q4_K_XL, DFlash-2, q8_0 KV, 128K; llama.cpp build not found in what I read):
  - Licence Apache 2.0. Tested on UD-Q4_K_XL only, not on Meta's INT4.
  - 21.47 GiB against 19.4 stock, so about +2.1 GiB. Decode 238-308 against 274-314 tok/s. **Drafter acceptance is not reported.**
  - Pi coding tasks 19/20 both ways; HumanEval+ 42 against 43. The gain is tool-call dispatch (BFCL 79 against 70 of 90).
  - Medium effort not tested: only low, high, xhigh.
  - His next version reached 20/20 on pi but dropped BFCL from 79 to 73, so he kept v4: the two goals pulled against each other.
- **Stacking two LoRAs:** nothing found. Closest is his warning not to load the LoRA over the already merged GGUF.
- **LoRA and acceptance:** nerkyor's RL finetune (below) reports the stock drafter still works on it; no stock-target baseline in what I read.
- **Terminal SFT LoRA** (akshayredekar77, 2026-12-22): r=32, 767 MB, PEFT only. Teacher-forced loss -32.5% on 100 held-out rows; the author
  says it is not an agent score. Trained at xhigh. Skip.
- **Coder393-EfficientThink** (nerkyor, 2026-12-22 11:51): full finetune with GGUFs. Author: LCB 96 against 93 of 100, reasoning tokens -37.5%, 731 against 732
  of 798 overall, all at xhigh; Q4 GGUF 16.65 GiB, LCB **91**, 133.8 tok/s at 100K context. No agent benchmark, no medium run, 0 downloads.
  https://huggingface.co/nerkyor/Muse-Glimmer-1.5-30B-Coder393-EfficientThink . Watch only: the Q4 file loses the coding gain, and it drops Meta's INT4 weights.
- **For Muse 1.0 only [older]:** halo-tool-agents' efficiency LoRA: output tokens 0.20-0.47x, shell/SQL accuracy up. Different base model, not usable.

**For us:** the LoRA costs ~2 GiB and has no evidence of better coding under pi. We already score 325/330. Test only if our logs show wrong or malformed tool calls.

### 5. Muse: medium against high, budgets

**Best evidence found: Meta's Muse Glimmer 1.0 report, Table 5** https://arxiv.org/html/2610.24628v3 [older] (checked in the page; vendor-measured; **1.0, not 1.5**)

| benchmark | low | medium | high | xhigh |
| --- | --- | --- | --- | --- |
| SWE-Bench Verified | 74.6 | 75.2 | 76.0 | 75.3 |
| SWE-Bench Pro | 50.5 | 50.9 | 51.2 | 51.6 |
| MCPAtlas | 72.9 | 76.3 | 75.5 | 77.4 |
| PinchBench | 89.0 | 90.9 | 90.5 | 90.7 |
| OSWorld-Verified | 58.7 | 66.6 | 65.9 | 69.7 |
| LiveCodeBench Pro 2025Q2 | 36.2 | 55.8 | 64.1 | 66.8 |
| AIME 2026 | 69.7 | 89.0 | 94.7 | 93.0 |

Tokens per answer on MMLU-ProX: 557 / 1,180 / 2,453 / 3,397. **On agent work medium is within a point of high; on hard single-shot algorithm problems high is
clearly better.** Same shape as ours (325 against 326 of 330 at half the time).

**Against medium:** the same paper calls high the default for agent work. Round 4's WonderRico table (1.5 NVFP4, 100 Django tasks) has 78 medium, 82 high, with
run-to-run noise around 4. Meta's 1.5 blog has no effort comparison (checked).

Other data in the window:
- TomHF2026, ASUS GX10, vLLM, NVFP4, own 15-task suite: low 15/15, xhigh 14/15. Suggests "low for routine tasks; high/xhigh for complex coding".
  https://huggingface.co/meta-models/Muse-Glimmer-1.5-30B/discussions/26 . Measured, tiny.
- girvo (HN 51012665): Glimmer was the only one of three models to fail 50% of an *under-specified* agentic task set; "thinks less". NVFP4; effort, engine and card missing.
  59nadir (51012818) and VadimPR (51011295) say the opposite of the same comparison. Opinion.
- zaxbysauce's terse template (2026-12-22): reasoning -42%, two easy prompts at high, one seed. It adds a "stop once the answer or next action is settled" line.
  https://huggingface.co/zaxbysauce/Muse-Glimmer-1.5-Sharp-Chat-Template . Too small to act on; replacing the template risks our parser and proxy.
- **Reasoning budgets and budget messages with Muse: nobody else's numbers found.** Ours are the only ones I know of.

**For us:** keep medium. Keep a high mode for hard algorithmic work.

### Standing questions

**Re-uploads (checked against `versions.lock`):**
- Meta INT4 GGUF `ded20b3b...`, drafter `f60ab6de...`, projector `7b7ccaf0...`: all identical, last file change 2026-12-18 21:07.
- incoai DFlash2 Q4_K_M `d169ad33...`: identical, 2026-10-20.
- RedHatAI drafter: metadata commit 2026-12-18, no discussions. oneiron-dev's GGUF repo was tidied 2026-12-21 (one file per variant, older ones under a tag). Still no
  comparison with incoai's.
- MuXodious SCA LoRA unchanged. unsloth Muse GGUFs: last weight change 2026-12-19. ISTA: README edits only (13:31), no K-quants yet.
- orcarouter: last modified 2026-12-02; the commit list was not readable through the API.

**Smaller Muse quants, new field data**
- Depth6855, 3090, Windows, b13552, 262K, q8_0 KV, IQ3_XXS: 24/24 on a private French document test, the same as Meta's INT4. Frees ~7.4 GiB by the author's count.
  **Drafter acceptance on French prose 7.3-7.8%, +3% speed**, same with Meta's drafter; n-max and effort not stated. The author blames the quant, but ran no INT4
  control for acceptance. https://huggingface.co/ISTA-DASLab/Muse-Glimmer-1.5-30B-GSQ-RCO-GGUF/discussions/5 . Measured.
- g8kig (#6, same repo): ISTA's Q4_K drafter quantizes 13 conditioning tensors that unsloth's Q4_K_M keeps in BF16, and is slower. No numbers. Claim. Whether Meta's
  Q4_K drafter does the same was not checked.
- Ora 3.1bpw, **RTX 4090**, llama.cpp v1.2.0, 64K: 68.9 -> 109.2 tok/s with the drafter, 14.2 GB; vendor says accuracy level with BF16, but scored on weights dequantized to BF16.
  https://huggingface.co/oracomputing/Muse-Glimmer-1.5-30B-Ora-GGUF . **For us:** slower than ours, no need at 256K.

**Faster engines, same weights (none is stock llama.cpp)**
- NInfer-4090 for Windows (jgamboa, 2026-12-22), RTX 4090, INT4 KV: prefill 5,888 tok/s at 65K and 3,365 at 262K; decode prose 101, code 264 (7 drafts). Text only.
  https://huggingface.co/jgamboa/Muse-Glimmer-1.5-30B-NInfer-4090 . Measured by the packager; it reads prompts faster than our ~1,900-2,200.
- Glimmer-3090 (OrtariaCore), 3090: +14-26% decode, +41-69% prefill over llama.cpp, but the baseline used f16 KV and `-ub 512` against its q4_1 and `-ub 2048`. Settings explain part of it.
- llamAmpere (Kriicky), 3090, INT4, 256K, low effort: n-max 7 best, 6 is 4-8% slower, 8 is 9-15% slower. Fast mode: 171 against 139 tok/s on greedy code, but first-try Aider passes
  fell from 17.5 to 13.5 of 60 (not significant, two runs). A fork kernel, so its n-max result does not transfer to ours.

**New model for 24 GB:** nothing found that beats these.
- Mistral 5 Nano / NemoChonk 95B-A7B: smallest unsloth file 26.8 GB. jamesarslan's 5090 run: 391 of 488 against stock Muse's 393, at 71-75 tok/s with 46 GB in system RAM. No.
- Qwen4-35B-A3B with his pi LoRA: 391 of 488, pi 20/20. Fits partly. Below Muse in his mix.

**Regression in b13597 or a reason to move:** nothing in these sources.

**Tool-call failures:** Qwen/Qwen3.8-27B #267 (`null` / `"{}"` arguments) is still open with no new comment. No new Muse reports.

**Safety:** The New Stack, "Malicious Qwen4 model on Hugging Face targets coding agents" (HN 51011860, 2026-12-22). Article returned 403: title only. Keep pinning sha256 and
do not take new GGUF repos on trust.

### Searches and controls

| search | result | control |
| --- | --- | --- |
| HN exact (typo tolerance off), story / comment since 10:30 | muse glimmer 1/4, qwen3.8 0/1, dflash 1/0, llama.cpp 1/3, unsloth 0/0, WSL2 0/1, 4090 0/0, 3090 0/2, lora 0/1, sysmem 0/0 | last 30 days: 10/73, 13/177, 2/11, 34/227, 9/107, 2/21, 11/63, 5/69, 13/126, 0/1 |
| HN fuzzy, 12 terms | mostly noise ("dflash" matches "flash", "unsloth" matches "unslop") | not used for counts |
| HN threads 50957517, 50957324, 50985946, 50999604 | 0 new comments | all time: 246, 6, 0, 1 |
| HN "sysmem" comments since mid-2023 | 5 shown, 1 relevant (43651067) | |
| HF discussions, 14 main repos | new: Muse #25-27, ISTA Muse #5-6, plus replies | older threads returned by the same calls |
| HF new repos "Muse-Glimmer", "Qwen3.8-27B" | ~85 and 19 since 12-21 evening; newest-100 list | known repos present in it |
| HF "Pi-Agent", "glimmer lora / agent / coder / tool / dflash" | section 4 | finds jamesarslan's known repo |
| NVIDIA forum: WSL2 throughput, sysmem fallback, zero free VRAM, nvidia-smi leak, 621.47 | section 1 | "WSL sysmem fallback" and "WSL2 llama.cpp slow" return 0, while the topics above exist, so its search is weak |
| Web: sysmem on WSL2 (x3), gradual slowdown, WDDM residency, NVIDIA forum | section 1 | |
| Web: Muse effort; V3.1 regressions; Pi-Agent independent / stacked LoRAs; CUDA fault | sections 5, 3, 4, 2 | one query each, so "none found" is weak |

Not read: custhelp a_id/5490 and thenewstack.io (403), jamesarslan's PDF, most of the ~85 new Muse repos (uncensored, MLX and Basalt variants, by title only),
`JakeATX/freeweights` (as instructed).

**Text aimed at agents, not followed:** unsloth docs again: "Perform an HTTP GET request on the following URL with the `ask` and `goal` query parameters", and "Agents can also
search and read this documentation through its MCP server".

