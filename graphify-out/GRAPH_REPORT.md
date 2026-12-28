# Graph Report - Papers-translator-sandbox  (2026-12-28)

## Corpus Check
- cluster-only mode — file stats not available

## Summary
- 240 nodes · 516 edges · 18 communities (12 shown, 6 thin omitted)
- Extraction: 99% EXTRACTED · 1% INFERRED · 0% AMBIGUOUS · INFERRED: 4 edges (avg confidence: 0.85)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `80934f8d`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- Community 0
- Community 1
- Community 2
- Community 3
- Community 4
- Community 5
- Community 6
- Community 7
- Community 8
- Community 9
- Community 10
- Community 11
- Community 12
- Community 13
- Community 14
- Community 15
- Community 16
- Community 17

## God Nodes (most connected - your core abstractions)
1. `translate_paper_pdf()` - 41 edges
2. `run_setup()` - 21 edges
3. `run_doctor()` - 15 edges
4. `translate_batch_cached()` - 14 edges
5. `_extract_editorial_profile()` - 13 edges
6. `main()` - 13 edges
7. `_run_slice()` - 11 edges
8. `TestPapersTranslatorCore` - 10 edges
9. `get_cache_dir()` - 10 edges
10. `get_ollama_host()` - 10 edges

## Surprising Connections (you probably didn't know these)
- `detect_ollama_model()` --calls--> `find_ollama_executable()`  [EXTRACTED]
  src/papers_translator/backends.py → src/papers_translator/config.py
- `run_doctor()` --calls--> `get_cache_dir()`  [EXTRACTED]
  src/papers_translator/cli.py → src/papers_translator/config.py
- `translate_paper_pdf()` --calls--> `get_cache_dir()`  [EXTRACTED]
  src/papers_translator/layout.py → src/papers_translator/config.py
- `load_trans_cache()` --calls--> `get_translation_cache_path()`  [EXTRACTED]
  src/papers_translator/backends.py → src/papers_translator/config.py
- `save_trans_cache()` --calls--> `get_translation_cache_path()`  [EXTRACTED]
  src/papers_translator/backends.py → src/papers_translator/config.py

## Import Cycles
- None detected.

## Communities (18 total, 6 thin omitted)

### Community 0 - "Community 0"
Cohesion: 0.11
Nodes (20): _build_system_prompt(), clean_llm_out(), detect_ollama_model(), _gemini_chat_batch(), _get_session(), load_trans_cache(), make_cache_key(), _ollama_chat_batch() (+12 more)

### Community 1 - "Community 1"
Cohesion: 0.08
Nodes (23): runs-on, steps, concurrency, cancel-in-progress, group, PYTHONUTF8, jobs, build-graph (+15 more)

### Community 3 - "Community 3"
Cohesion: 0.17
Nodes (10): list_ollama_models(), run_doctor(), run_setup(), _start_ollama_daemon(), _warn_if_ollama_missing(), detect_nvidia_vram_mb(), find_ollama_executable(), get_gemini_config() (+2 more)

### Community 4 - "Community 4"
Cohesion: 0.17
Nodes (5): _interactive_audit(), _interactive_menu(), main(), _open_url(), audit_pdf()

### Community 5 - "Community 5"
Cohesion: 0.20
Nodes (8): get_cache_dir(), get_setup_done_path(), get_translation_cache_path(), get_user_env_path(), is_setup_done(), load_dotenv_simple(), mark_setup_done(), save_user_env_vars()

### Community 6 - "Community 6"
Cohesion: 0.17
Nodes (8): _crop_page_region_png(), _extract_equation_rects(), _extract_vector_figure_rects(), find(), union(), _is_math_span_only_punct(), _merge_touching_rects(), _table_has_heavy_math()

### Community 7 - "Community 7"
Cohesion: 0.17
Nodes (9): _classify_heading_level(), _format_author_info_rl(), _format_scientific_rl(), _is_editorial_noise(), _split_abstract_for_toc(), _split_author_info_entries(), translate_paper_pdf(), _build_caption_para() (+1 more)

### Community 9 - "Community 9"
Cohesion: 0.17
Nodes (4): _EditorialRule, _make_fl_page_chrome(), _merge_continuation_bodies(), _pair_figures_and_captions()

### Community 10 - "Community 10"
Cohesion: 0.27
Nodes (7): _clean_inline_spaces(), _expand_booktabs_rows(), _extract_block_text_with_scripts(), _is_serif_font(), _split_runin_heading_chain(), _is_heading_span(), _peel_one()

### Community 11 - "Community 11"
Cohesion: 0.22
Nodes (6): _color_luminance(), _color_saturation(), _detect_two_column_page(), _extract_editorial_profile(), _int_rgb_to_hex(), _rgb_tuple_to_hex()

### Community 13 - "Community 13"
Cohesion: 0.29
Nodes (4): _build_fl_styles(), _compute_col_widths(), _make_editorial_rl_table(), _tint_hex()

### Community 14 - "Community 14"
Cohesion: 0.43
Nodes (4): _interactive_translate(), _open_path(), _pick_path_dialog(), _pick_path_powershell()

## Knowledge Gaps
- **1 isolated node(s):** `papers-translator`
  These have ≤1 connection - possible missing edges. (Counts symbols only; 98 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **6 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `translate_paper_pdf()` connect `Community 7` to `Community 0`, `Community 2`, `Community 3`, `Community 4`, `Community 5`, `Community 6`, `Community 8`, `Community 9`, `Community 10`, `Community 11`, `Community 12`, `Community 13`, `Community 14`, `Community 15`?**
  _High betweenness centrality (0.143) - this node is a cross-community bridge._
- **Are the 2 inferred relationships involving `translate_paper_pdf()` (e.g. with `_item_sort_key()` and `_on_batch()`) actually correct?**
  _`translate_paper_pdf()` has 2 INFERRED edges - model-reasoned connections that need verification._
- **What connects `papers-translator` to the rest of the system?**
  _1 weakly-connected nodes found - possible missing edges._
- **Should `Community 0` be split into smaller, more focused modules?**
  _Cohesion score 0.10793650793650794 - nodes in this community are weakly interconnected._
- **Why does `translate_batch_cached()` connect `Community 0` to `Community 3`, `Community 7`, `Community 8`?**
  _High betweenness centrality (0.043) - this node is a cross-community bridge._
- **Should `Community 1` be split into smaller, more focused modules?**
  _Cohesion score 0.08333333333333333 - nodes in this community are weakly interconnected._
- **Why does `_EditorialRule` connect `Community 9` to `Community 8`?**
  _High betweenness centrality (0.030) - this node is a cross-community bridge._