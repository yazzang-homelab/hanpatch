@ GTA Advance Korean text research bridge -- legacy prologue trampolines and
@ the production fault halt. ARM7TDMI Thumb.
@
@ Hook contract (applied and byte-verified by the parent, not here):
@   each hooked original entry gets the word-aligned 8-byte sequence
@       ldr r3, [pc, #0]      @ 0x4B00
@       bx  r3                @ 0x4718
@       .word target | 1
@   so only r3 is clobbered. Every hooked routine takes <= 3 arguments, so r3
@   is dead at entry. Callee-saved registers and the stack are untouched by
@   the hook; the original push happens below, re-executed byte-exactly.
@
@ Each trampoline re-executes the ORIGINAL first 8 bytes of the routine (the
@ bytes the hook overwrote; none contain a PC-relative instruction, see
@ gta_legacy_prologue_expect in gta_bindings.c) and then jumps to entry + 8.
@ The jump uses r3, which is scratch at that point in every one of these
@ prologues (the originals do not read r3 before the first bl/ldr).
@
@ Because each trampoline tail-jumps (bx, not bl), the original's own return
@ (pop {..., pc} to the hook caller's lr) is what returns, so any value the
@ original leaves in r0 is preserved: draw_left 0x08063FAC returns its final
@ x cursor in r0 (0x0806401C mov r0, r6) and gta_bind_legacy_draw_left is
@ declared int32_t to carry it. draw_center / draw_right have no specified
@ return and are void in C.
@
@ Reached ONLY from gta_bindings.c for strings that are not in the pack's
@ KO text interval. No RAM global, no state.

    .syntax unified
    .cpu arm7tdmi
    .thumb
    .text


@ ---- 0x08063FAC draw_left(str, x, y) -> r0 = final x ----------------------
    .align 2
    .global gta_legacy_draw_left_tramp
    .thumb_func
gta_legacy_draw_left_tramp:
    push    {r4, r5, r6, r7, lr}    @ B5F0
    mov     r7, r8                  @ 4647
    push    {r7}                    @ B480
    adds    r5, r0, #0              @ 1C05
    ldr     r3, =0x08063FB5         @ 0x08063FAC + 8, Thumb bit
    bx      r3

@ ---- 0x08064028 draw_center(str, x, y) ------------------------------------
    .align 2
    .global gta_legacy_draw_center_tramp
    .thumb_func
gta_legacy_draw_center_tramp:
    push    {r4, r5, r6, r7, lr}    @ B5F0
    mov     r7, r8                  @ 4647
    push    {r7}                    @ B480
    adds    r4, r0, #0              @ 1C04
    ldr     r3, =0x08064031         @ 0x08064028 + 8, Thumb bit
    bx      r3

@ ---- 0x080640B0 draw_right(str, x, y) -------------------------------------
    .align 2
    .global gta_legacy_draw_right_tramp
    .thumb_func
gta_legacy_draw_right_tramp:
    push    {r4, r5, r6, r7, lr}    @ B5F0
    mov     r7, r8                  @ 4647
    push    {r7}                    @ B480
    adds    r4, r0, #0              @ 1C04
    ldr     r3, =0x080640B9         @ 0x080640B0 + 8, Thumb bit
    bx      r3

@ ---- 0x080634F0 show_message(id, flag) -> r0 = 0/1 -----------------------
@ Original first 8 bytes: F0B5 5746 4E46 4546 (push {r4-r7,lr}; mov r7,sl;
@ mov r6,r9; mov r5,r8). r3 is scratch: the original next executes
@ push {r5,r6,r7}; sub sp,#328; adds r7,r1,#0 and loads r2 from the pool
@ before touching r3. Reached only from gta_dialogue_bindings.c for messages
@ whose selected text is outside the pack's KO text interval.
    .align 2
    .global gta_legacy_message_tramp
    .thumb_func
gta_legacy_message_tramp:
    push    {r4, r5, r6, r7, lr}    @ B5F0
    mov     r7, sl                  @ 4657
    mov     r6, r9                  @ 464E
    mov     r5, r8                  @ 4645
    ldr     r3, =0x080634F9         @ 0x080634F0 + 8, Thumb bit
    bx      r3

@ ---- fault halt -----------------------------------------------------------
@ gta_fault_halt(code): r0 = GTA_FAULT_* code (gta_renderer.h: 1 header,
@ 2 span, 3 glyph missing, 4 decode, 5 arg, 6 mode, 7 glyph cell, 8 index),
@ r1 = 0x4B4F4654 ("KOFT"). Spins forever so an emulator/debugger sees the
@ code in r0 and the magic in r1 at the halt PC. Interrupts are left as they
@ were. No RAM mailbox: none has been evidenced as free. Never returns.
    .align 2
    .global gta_fault_halt
    .thumb_func
gta_fault_halt:
    ldr     r1, =0x4B4F4654
1:
    b       1b

    .pool
    .end
