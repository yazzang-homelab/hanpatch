@ GTA Advance Korean text research bridge -- HUD legacy prologue trampoline.
@ ARM7TDMI Thumb. Separate from the shared gta_legacy.S on purpose: the HUD
@ hook has FOUR arguments, so r3 is live and the 8-byte r3-clobbering hook
@ contract of gta_legacy.S does not apply here.
@
@ Hook front (16 bytes, applied and byte-verified by the parent, not here):
@       push {r3}               @ B408
@       ldr  r3, [pc, #8]       @ 4B02
@       mov  ip, r3             @ 469C
@       pop  {r3}               @ BC08
@       bx   ip                 @ 4760
@       nop                     @ 46C0
@       .word target | 1
@ so at gta_hook_hud_text entry every argument register (r0-r3) is intact
@ and only ip is clobbered (ip is scratch under the EABI).
@
@ This trampoline re-executes the ORIGINAL first 16 bytes of 0x0802E04C
@ (F0B5 5746 4E46 4546 E0B4 FCB0 071C 61AC -- the last instruction,
@ add r4, sp, #388, is SP-relative and therefore position independent; none
@ is PC-relative) and jumps to 0x0802E05C (+ Thumb bit = 0x0802E05D). r3 is
@ still the fourth argument of the original at that point and MUST survive,
@ so the jump target travels through ip with r3 saved around the pool load.
@ The push/pop pair happens after `sub sp, #496`, on the same stack the
@ original just reserved; it is balanced before the jump, so the frame the
@ original sees is exactly its own.
@
@ Reached ONLY from gta_hud_bindings.c for strings that are not in the
@ pack's KO text interval. No RAM global, no state.

    .syntax unified
    .cpu arm7tdmi
    .thumb
    .text

@ ---- 0x0802E04C hud_text(aux, src, alt, style) -> r0 = next source -------
    .align 2
    .global gta_legacy_hud_tramp
    .thumb_func
gta_legacy_hud_tramp:
    push    {r4, r5, r6, r7, lr}    @ F0B5
    mov     r7, sl                  @ 5746
    mov     r6, r9                  @ 4E46
    mov     r5, r8                  @ 4546
    push    {r5, r6, r7}            @ E0B4
    sub     sp, #496                @ FCB0
    adds    r7, r0, #0              @ 071C
    add     r4, sp, #388            @ 61AC
    push    {r3}
    ldr     r3, =0x0802E05D         @ 0x0802E04C + 16, Thumb bit
    mov     ip, r3
    pop     {r3}
    bx      ip

    .pool
    .end
