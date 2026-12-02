@ GTA Advance Korean text research bridge -- BRIEFING owner entry stubs and
@ legacy prologue trampolines. ARM7TDMI Thumb.
@
@ Why separate entry stubs: the three briefing hooks need the CALLER's SP
@ and LR as extra C arguments (frame-context authority, see
@ gta_briefing_owner.h), and the game's SP at these calls may be 4 mod 8,
@ so the C call must run on a dynamically 8-aligned stack. Each stub
@   - saves r4-r6(/r7) and LR,
@   - keeps the pre-alignment SP in r5,
@   - computes the caller SP (= SP at hook entry) and captures LR,
@   - aligns SP down to 8 and marshals the stack arguments (EABI: 5th at
@     [sp], 6th at [sp, #4]),
@   - calls the C hook, restores the exact SP and r4-r7, returns through the
@     saved LR with `pop {r3}; bx r3` (r3 is scratch on return; none of
@     these routines returns anything in r3).
@ The hook fronts (applied and byte-verified by the parent, not here):
@   substitute 0x0802DF34 / count 0x0800725C -- 8 bytes
@       ldr r3, [pc, #0]; bx r3; .word target|1        (r3 clobbered; both
@       routines take <= 3 arguments so r3 is not an argument)
@   draw 0x0800732C -- 12 bytes, r3 IS the fourth argument
@       push {r3}; ldr r3, [pc, #4]; bx r3; nop; .word target|1
@       so the draw stub FIRST pops r3, restoring the argument and the SP.
@
@ Trampolines replay the exact displaced instructions once (none is
@ PC-relative; bytes in gta_briefing_prologue_expect) and jump to the
@ continuation through r3, which is dead at each continuation:
@   0x0802DF3D: next reads of r3 are writes (0x0802DF4E adds r3, r0, #0)
@   0x08007265: first r3 use is 0x080072F4 movs r3, #0
@   0x08007339: r3 (4th arg) was consumed by the replayed adds r5, r3, #0;
@               next use is 0x0800734C ldr r3, [pc, #96]
@ Reached ONLY from gta_briefing_bindings.c for legacy sources.

    .syntax unified
    .cpu arm7tdmi
    .thumb
    .text

@ ---- entry: 0x0802DF34 substitute(src, dst) -> 0/1 -------------------------
@ C: gta_hook_briefing_substitute(src, dst, caller_sp, caller_lr)
    .align 2
    .global gta_hook_briefing_substitute_entry
    .thumb_func
gta_hook_briefing_substitute_entry:
    push    {r4, r5, r6, lr}
    mov     r5, sp                  @ pre-alignment SP (entry SP - 16)
    adds    r2, r5, #0
    adds    r2, #16                 @ caller SP = SP at hook entry
    mov     r3, lr                  @ caller LR
    mov     r4, sp
    lsrs    r4, r4, #3
    lsls    r4, r4, #3              @ align down to 8
    mov     sp, r4
    bl      gta_hook_briefing_substitute
    mov     sp, r5
    pop     {r4, r5, r6}
    pop     {r3}
    bx      r3

@ ---- entry: 0x0800725C count(requested_line, dst, src) -------------------
@ C: gta_hook_briefing_count(requested_line, dst, src, caller_sp, caller_lr)
    .align 2
    .global gta_hook_briefing_count_entry
    .thumb_func
gta_hook_briefing_count_entry:
    push    {r4, r5, r6, lr}
    mov     r5, sp
    adds    r3, r5, #0
    adds    r3, #16                 @ caller SP (4th argument)
    mov     r4, lr                  @ caller LR (5th argument, stack)
    mov     r6, sp
    lsrs    r6, r6, #3
    lsls    r6, r6, #3
    subs    r6, #8                  @ aligned frame with one stack slot
    mov     sp, r6
    str     r4, [sp, #0]
    bl      gta_hook_briefing_count
    mov     sp, r5
    pop     {r4, r5, r6}
    pop     {r3}
    bx      r3

@ ---- entry: 0x0800732C draw(requested_line, display_row, src, map_row) ---
@ C: gta_hook_briefing_draw(requested_line, display_row, src, map_row,
@                           caller_sp, caller_lr)
    .align 2
    .global gta_hook_briefing_draw_entry
    .thumb_func
gta_hook_briefing_draw_entry:
    pop     {r3}                    @ veneer pushed the 4th argument
    push    {r4, r5, r6, r7, lr}
    mov     r5, sp
    adds    r4, r5, #0
    adds    r4, #20                 @ caller SP (5th argument, stack)
    mov     r6, lr                  @ caller LR (6th argument, stack)
    mov     r7, sp
    lsrs    r7, r7, #3
    lsls    r7, r7, #3
    subs    r7, #8                  @ aligned frame with two stack slots
    mov     sp, r7
    str     r4, [sp, #0]
    str     r6, [sp, #4]
    bl      gta_hook_briefing_draw
    mov     sp, r5
    pop     {r4, r5, r6, r7}
    pop     {r3}
    bx      r3

@ ---- 0x0802DF34 substitute(src, dst) -> r0 = 0/1 -------------------------
@ Original first 8 bytes: F0B5 4F46 4646 C0B4
    .align 2
    .global gta_legacy_brf_substitute_tramp
    .thumb_func
gta_legacy_brf_substitute_tramp:
    push    {r4, r5, r6, r7, lr}    @ F0B5
    mov     r7, r9                  @ 4F46
    mov     r6, r8                  @ 4646
    push    {r6, r7}                @ C0B4
    ldr     r3, =0x0802DF3D         @ 0x0802DF34 + 8, Thumb bit
    bx      r3

@ ---- 0x0800725C count(requested_line, dst, src) -> r0 = count ------------
@ Original first 8 bytes: F0B5 4F46 4646 C0B4
    .align 2
    .global gta_legacy_brf_count_tramp
    .thumb_func
gta_legacy_brf_count_tramp:
    push    {r4, r5, r6, r7, lr}    @ F0B5
    mov     r7, r9                  @ 4F46
    mov     r6, r8                  @ 4646
    push    {r6, r7}                @ C0B4
    ldr     r3, =0x08007265         @ 0x0800725C + 8, Thumb bit
    bx      r3

@ ---- 0x0800732C draw(requested_line, display_row, src, map_row) -> 0/1 ---
@ Original first 12 bytes: F0B5 4746 80B4 8046 0E1C 1D1C
    .align 2
    .global gta_legacy_brf_draw_tramp
    .thumb_func
gta_legacy_brf_draw_tramp:
    push    {r4, r5, r6, r7, lr}    @ F0B5
    mov     r7, r8                  @ 4746
    push    {r7}                    @ 80B4
    mov     r8, r0                  @ 8046
    adds    r6, r1, #0              @ 0E1C
    adds    r5, r3, #0              @ 1D1C
    ldr     r3, =0x08007339         @ 0x0800732C + 12, Thumb bit
    bx      r3

    .pool
    .end
