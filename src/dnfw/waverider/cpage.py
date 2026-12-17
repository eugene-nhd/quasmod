"""Compile Waverider's C page renderer (`csrc/waverider/page.c`) for `coldfire.compose`.

One subject: the generated header and the source in, the linked bytes out. The
header (`wr_gen.h`: the control table and the wave spans) is written beside a
temporary copy of nothing else; `page.c` is compiled from the repository.

Only `scripts/gen_waverider_code.py` (and the test that replays it) need this and the
m68k GCC it drives; applying the mod reads the committed bytes.
"""

from __future__ import annotations

import pathlib
import tempfile

from ..patch import cbuild

SOURCE = pathlib.Path(__file__).resolve().parents[3] / "csrc" / "waverider" / "page.c"
ENTRY = "wr_page_draw"
POLL = "wr_poll"                        # the UI loop's redraw test (coldfire.POLL_SITE)
# v0.14: the sample link (csrc/sampler), linked into the same chunk
LINK_SOURCES = [SOURCE.parents[1] / "sampler" / "link.c", SOURCE.parents[1] / "sampler" / "hooks.S",
                SOURCE.parents[1] / "sampler" / "smp_page.c", SOURCE.parents[1] / "sampler" / "rec.c",
                SOURCE.parents[1] / "sampler" / "fmt.c", SOURCE.parent / "md_page.c",
                SOURCE.parent / "mfx_hooks.S",                       # v0.633: the effects' FLTR pages
                SOURCE.parent / "mfx_dcut_reads.c", SOURCE.parent / "mfx_dcut_reads.S",
                SOURCE.parent / "mfx_dcut_mod.c", SOURCE.parent / "mfx_dcut_mod.S",
                SOURCE.parent / "mfx_dcut_smooth.c", SOURCE.parent / "mfx_dcut_smooth.S",
                SOURCE.parent / "route.c", SOURCE.parent / "route_hooks.S",   # v0.640: ROUTE AUDIO TO
                SOURCE.parents[1] / "sampler" / "slice.c",
                SOURCE.parents[1] / "sampler" / "lib.c",
                SOURCE.parents[1] / "sampler" / "pools.c",          # v0.38: per-project pools
                SOURCE.parents[1] / "sampler" / "erase.c",          # v0.39: ERASE MOD DATA
                SOURCE.parents[1] / "sampler" / "fastload.c",       # the fast link (drive lane)
                # (v0.64: rectrig.c, FLEX's recorder trigs and buffers, gone: docs/flex-removal.md)
                SOURCE.parents[1] / "sampler" / "tune.c",           # v0.61: microtuning
                SOURCE.parents[1] / "jump" / "jump.c", SOURCE.parents[1] / "jump" / "hooks.S",   # DIRECT JUMP
                SOURCE.parents[1] / "slides" / "slide.c", SOURCE.parents[1] / "slides" / "hooks.S",   # parameter slides
                # 0.648-t27: TRIG MODE SLICES
                SOURCE.parents[1] / "sampler" / "slice_mode.c", SOURCE.parents[1] / "sampler" / "slice_mode.S"]
LINK_ENTRIES = ["smp_rx_hook", "smp_panel_clock_wrap", "smp_load_type", "kb_rec_hook", "smp_hi", "smp_walk", "smp_booted", "smp_key", "smp_cmds", "smp_quant_hook", "smp_tdm_hook", "smp_tdm_sent", "smp_tdm_heard", "smp_retries", "smp_saved", "smp_boot", "smp_save_recording", "smp_save_mark", "smp_load", "smp_lstate", "smp_ui_pop", "wr_screen", "rec_combo", "wr_lfo_mask", "rec_overlay", "rec_src", "rec_dest", "smp_ram", "rec_phase", "trim_slot", "trim_n", "trim_s", "trim_e", "nm_cur", "nm_text", "slc_state", "slc_page_seen", "smp_analyse", "smp_analysis", "smp_onsets", "smp_slices_set", "smp_slices_get", "slc_keynotes", "slc_nfr", "slc_sl", "slc_ns", "slc_cur", "slc_grid_n", "smp_pos", "smp_pos_at", "smp_periods", "smp_mod_apply", "smp_dir_ok", "smp_meta_ok", "smp_lst_open", "smp_fb_open", "smp_fb_folder", "smp_fb_cur", "rec_pv_on", "smp_func_held", "smp_question_up", "sn_opens", "sn_results", "sn_up", "smp_machine_commit", "smp_fb_store", "smp_lib_refresh", "smp_lib_pending", "smp_lp_queued", "smp_lib_load", "smp_lib_slot_of", "smp_lib_preview", "smp_lib_preview_stop", "smp_fb_rowtext", "smp_mq_off", "smp_fb_mcur", "smp_fb_auto_preview", "smp_fb_quick", "smp_fb_bank_view", "smp_lp_done", "smp_lp_full", "smp_lib_state", "smp_lib_writes", "smp_held_lo", "smp_held_hi", "smp_knob_d", "smp_knob_at", "smp_knob_seq", "smp_dsp_load", "smp_load_peak", "smp_load_seen", "smp_load_at", "rec_state", "rec_heard", "slc_kb_c", "slc_alloc_n", "smp_tables", "smp_pv_state", "trim_zoom", "trim_head_x", "rec_rlen", "rec_link", "rec_room", "as_done", "rec_saved_slot", "rec_rstrt", "rec_thres", "rec_src", "rec_chan", "smp_rec_place", "smp_slot_empty", "smp_pl_dirp", "rec_combo", "rec_overlay", "rec_peak", "rec_mon", "rec_sent_chan", "slc_view0", "slc_vpeak", "slc_fv_n", "slc_fv_lo", "slc_fv_hi", "slc_fv_stereo", "slc_mid_reads", "slc_mid_views", "slc_mid_info", "slc_mid_data", "slc_fine_views", "slc_live_sends", "slc_grid_jumps", "slc_follows", "slc_snaps", "smp_fine_reads", "smp_frames_read", "tn_retune", "tn_poll", "tn_pop", "tn_draw", "tn_kb_draw", "tn_kb_up", "tn_visible", "tn_set", "tn_offset", "tn_publish", "tn_cur", "tn_root", "tn_mask", "tn_ui", "tn_user", "tn_snap", "tn_sel", "tn_frames", "tn_writes", "tn_reads", "tn_bad", "tn_owner", "tn_opens", "tn_note", "tn_from",
                # DIRECT JUMP (csrc/jump, docs/jump.md)
                "jmp_cue", "jmp_tick", "jmp_arm", "jmp_switch", "jmp_tracks", "jmp_key", "jmp_poll",
                "jmp_on", "jmp_armed", "jmp_pending", "jmp_count", "jmp_last", "jmp_loaded", "jmp_dirty",
                "jmp_reads", "jmp_writes", "jmp_to", "jmp_from",
                # v0.38: per-project pools (pools.c, hooks.S)
                "smp_pj_begin_hook", "smp_pj_loaded_hook", "smp_pj_end_hook", "smp_pj_new_hook", "smp_pj_begins", "smp_pj_ends", "smp_pj_loads", "smp_pj_news", "smp_pj_slot", "smp_pj_newslot", "smp_pj_last", "smp_blank_req", "smp_blank_sent", "smp_pl_on", "smp_pl_owner", "smp_pl_state", "smp_pl_writes", "smp_pl_switches", "smp_pl_lists_written", "smp_pl_events", "smp_pl_src", "smp_pl_boot_case", "smp_pl_gen", "smp_pl_skipped", "smp_pl_mismatch", "smp_discard", "smp_rename",
                 # v0.38: the count to the DSP after a live add (link.c K_HEAD)
                 "smp_heads", "smp_head_due", "smp_head_min", "smp_count_cover",
                 # v0.39: ERASE MOD DATA (erase.c)
                 "smp_er_lock", "smp_er_req", "smp_er_state", "smp_er_err", "smp_er_sector", "smp_er_value",
                 "smp_er_done", "smp_er_total", "smp_er_trims", "smp_er_reads", "smp_er_checks", "smp_er_nchecks",
                 "smp_er_job", "smp_er_start", "smp_er_poll", "smp_fb_menu",
                 "smp_er_retries", "smp_er_waits", "smp_er_resume",   # v0.41
                 # v0.40: the slice menus' wait, LINKED points, the playhead's redraw (gate: slice, samplist)
                 "slc_pop", "slc_poll", "slc_draw", "slc_stock_asked", "slc_fails", "slc_linked", "smp_norm_state",
                 "smp_pl_quiesce", "smp_analysis_slot", "smp_slot_frames", "wr_draws", "smp_pos_in", "smp_playhead",
                 # v0.40: folders inside folders (lib.c, smp_page.c)
                 "smp_lib_fpar", "smp_fb_titletext", "smp_fb_delete",
                 "smp_slot_fmt",          # stereo stage 1: a slot's format (the gate's stereo step)
                 "smp_lst_lock", "smp_knob_code",   # v0.637: the trig-held SAMP list (gate trigsamp)
                 "smp_fl_state", "smp_fl_why", "smp_fl_chunks", "smp_fl_fallbacks"]   # the fast link (fastload.c)
# parameter slides (csrc/slides, dnfw.slides): the hooks and the state the checks read
SLIDE_ENTRIES = ["sl_first_lock_hook", "sl_panel_dispatch", "sl_pre_hook", "sl_pre", "sl_apply", "sl_smooth", "sl_build", "sl_clear", "sl_load", "sl_save",
                 "sl_lock_get", "sl_lock_set", "sl_v", "sl_cap", "sl_started", "sl_ticks"]
# v0.633: the effects' FLTR pages (mfx_hooks.S, page.c, md_page.c)
MFX_ENTRIES = ["mfx_f1", "mfx_f2", "mfx_fltr_draw", "mfx_page_draw", "msel_pic", "msel_picture", "mfx_filter_commit", "mfx_page_shown"]
DCUT_READ_ENTRIES = ["mfx_dcut_live_read", "mfx_dcut_step_read", "mfx_dcut_lock_read", "mfx_dcut_load_word",
                     "mfx_dcut_sound_value", "mfx_dcut_lock_value", "mfx_dcut_modulate",
                     "mfx_dcut_lfo_mod", "mfx_dcut_controller_mod", "mfx_dcut_pitch_mod",
                     "mfx_dcut_smooth_enter", "mfx_dcut_smooth_exit",
                     "mfx_dcut_smooth_mask", "mfx_dcut_smooth_correct",
                     "mfx_dcut_hp_lock", "mfx_dcut_recount", "mfx_dcut_track_copy",
                     "mfx_dcut_page_paste", "mfx_dcut_page_merge", "mfx_dcut_track_paste"]
# v0.640: ROUTE AUDIO TO (route.c, route_hooks.S): the hooks and the state the checks read
ROUTE_ENTRIES = ["rt_undo_ctor", "rt_clear_call", "rt_restore_call", "rt_menu_first", "rt_ctor", "rt_draw", "rt_key", "rt_leds", "rt_leds_thunk", "rt_name_fn", "rt_open",
                 "rt_menu_add", "rt_mask", "rt_words", "rt_cur", "rt_gen", "rt_view", "rt_held", "rt_refused",
                 "rt_toggles", "rt_solves", "rt_targets", "rt_load", "fx_page_draw", "tr_pend_stub", "tr_view",
                 "rt_stops", "rt_shortcuts", "rt_fx_key", "rt_stop_key", "wr_fx_named",
                 "rt_stop_presses",       # v0.642
                 "rt_pat", "rt_pat_cur", "rt_pat_switches", "rt_follow", "rt_follow_ui", "rt_pattern", "rt_busy",
                 "rt_yes_opens", "rt_hints", "rt_fx_hint", "rp_writes", "rp_reads", "rp_bad",
                 "rt_pat_set", "rt_pat_resync", "tn_touch", "rt_said", "rt_watch",   # v0.643
                 "rt_pat_redraws",   # v0.644
                 "rt_marks", "smp_skip_at", "smp_blown_at", "smp_late_blocks"]
# 0.648-t27: TRIG MODE SLICES (sampler/slice_mode.c, slice_mode.S): the hooks and the state the checks read
SLM_ENTRIES = ["slm_get_hook", "slm_set_hook", "slm_menu_copy", "slm_menu_end_hook", "slm_key_hook", "slm_play_hook",
               "slm_voice_hook", "slm_page_hook", "slm_led_hook", "slm_rec_hook", "slm_count", "slm_mode",
               "slm_key", "slm_play", "slm_voice", "slm_rec", "slm_page", "slm_leds",
               "slm_menu_n", "slm_plays", "slm_voiced", "slm_recorded",
               "slm_last_voice", "slm_last_rec"]
LINK_ENTRIES = LINK_ENTRIES + SLIDE_ENTRIES + MFX_ENTRIES + DCUT_READ_ENTRIES + ROUTE_ENTRIES + SLM_ENTRIES


def available() -> bool:
    return cbuild.available()


def compile_page(header: str, *, base: int) -> tuple[bytes, dict[str, int], int]:
    """-> (image, symbols, bss) of page.c linked at BASE, with HEADER as wr_gen.h."""
    with tempfile.TemporaryDirectory(prefix="wr_gen_", dir=SOURCE.parent) as tmp:
        (pathlib.Path(tmp) / "wr_gen.h").write_bytes(header.encode())
        from ..sampler import machines as SM
        from . import dsp
        defines = {"SMP_MIRROR": hex(SM.MIRROR), "SMP_MIRROR_BYTES": hex(SM.MIRROR_BYTES),
                   "SMP_POOL_DDR": hex(dsp.SMP_POOL_DDR), "LINK_SEED": hex(SM.LINK_SEED),
                   "POOL_MAGIC": hex(SM.POOL_MAGIC) + "u", "NAMES_OFFSET": SM.NAMES_OFFSET,
                   "NAME_BYTES": SM.NAME_BYTES, "DATA_OFFSET": hex(SM.DATA_OFFSET),
                   "POOL_SLOTS": SM.POOL_SLOTS, "STEREO": int(SM.STEREO)}
        for name in ("POOL_BYTES", "REC_OFFSET", "REC_END", "RAM_PROVEN", "SLICE_AREA", "TABLE_AREA", "TABLE_ROOM", "TABLE_READY", "TABLE_MAGIC", "TABLE_LOAD", "CMD_OFFSET", "STATUS_MAGIC", "TDM_TAG",
                     "RX_MAGIC", "TX_MAGIC", "POS_MAGIC", "POS_NONE", "POS_ONE", "META_PTR", "META_PTR_MAGIC", "META_MAGIC", "META_FOLDERS",
                     "META_FOLDER_BYTES", "META_SLOT_BYTES", "META_NAME_BYTES", "META_BYTES", "LIBID_OFFSET"):      # v0.16; v0.25 POS
            defines[name] = hex(getattr(SM, name)) + "u"
        for name in ("REC_FIRST", "REC_SLOTS", "REC_SLOT_SHIFT", "CMD_SEND", "CMD_VERIFY", "CMD_PROBE", "CMD_PREVIEW", "CMD_SCAN", "CMD_LINK",
                     "RX_WORDS", "TX_WORDS", "CMD_WORDS",
                     "RETIRED_TYPE", "RETIRED_AS", "RETIRED_MASK"):    # v0.635: FLEX's old type, LOADed as a ONESHOT (hooks.S)
            defines[name] = int(getattr(SM, name))
        from ..mfx2 import program as _mfx2       # v0.640: the route record (route.c, link.c)
        defines.update({"RT_WORDS": _mfx2.ROUTE_WORDS, "RT_MAGIC": hex(_mfx2.ROUTE_MAGIC) + "u",
                        "RT_OFFSET": hex(_mfx2.ROUTE_OFFSET) + "u", "RT_STOP": _mfx2.ROUTE_STOP})
        import os
        if os.environ.get("DNFW_SMP_STORE_TEST"):
            # an emulator-only build: the +Drive region inside the emulator's 15 MB device
            # (never shipped: scripts/gen_waverider_code.py refuses to write it)
            sector, floor = os.environ["DNFW_SMP_STORE_TEST"].split(",")
            defines.update({"STORE_SECTOR": sector + "u", "STORE_FLOOR": floor + "u"})
        linked = cbuild.build([SOURCE, *LINK_SOURCES], base=base,
                              entries=[ENTRY, POLL, *LINK_ENTRIES],
                              include=[pathlib.Path(tmp)], defines=defines)
    # libgcc's 64-bit helpers use instructions the ColdFire lacks (an illegal-instruction
    # exception on the instrument, found in the emulator in v0.16): none may be linked
    wide = sorted(n for n in linked.symbols if n.endswith("di3") or n.endswith("di4"))
    if wide:
        raise RuntimeError(f"the page renderer links libgcc's 64-bit helpers {wide}: use 32-bit arithmetic")
    return linked.image, linked.symbols, linked.bss
