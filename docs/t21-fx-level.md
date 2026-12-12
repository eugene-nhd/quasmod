# T21 FX source page and track level

On FX tracks the source page displays routing. The page-count reader already advertised one page. Its descriptor lookup nevertheless returned the shared empty page, whose nine control IDs are all zero. The LEVEL encoder therefore had no destination. In the same setup the AMP page could change Track Level.

The ColdFire page reader now returns an FX-specific descriptor only for page zero. It retains eight unused controls and assigns the native Track Level parameter (ID 10) to the final column. Invalid pages and unknown types still return the original shared empty page. The page title and subtitle use the stock string layout. There is no write to the empty descriptor or the kit during page lookup.

This change affects controller dispatch only. The SHARC program, level curve, sample selection, lock scaling, FX processing and DTIM are unchanged.

## Regression coverage

- `test/test_t21_fx_level.py` checks the compiled descriptor and rejects incorrect evidence, including idle controls reported as active, changed synth slots, a different voice and a stationary level.
- The `fx-level` step runs through the calibrated ColdFire emulator. It selects a real FX machine on track 2, checks that ordinary A–H turns leave its sound and level alone, then follows the allocated voice through the control frames. The ninth encoder is exercised in both directions. The stock smoother gets 192 extra audio periods at the start and the two endpoints. Each settled frame must follow the display within one level unit and both legs must move. This is an encoder and frame check. Acoustic output and physical knob latency require a separate test.

A release still requires all ordinary checks including the original chip references. A successful partial run gives no release clearance.
