@ GTA Advance Korean text research bridge -- package counter trampoline.
@ ARM7TDMI Thumb. 0x080300A8 takes two arguments (r0 sel, r1 id), so the
@ shared 8-byte r3-clobbering hook applies. Re-executes the original first
@ 8 bytes (F0B5 85B0 021C 0F1C, none PC-relative) and jumps to 0x080300B0
@ (+Thumb 0x080300B1).

    .syntax unified
    .cpu arm7tdmi
    .thumb
    .text

    .align 2
    .global gta_legacy_package_tramp
    .thumb_func
gta_legacy_package_tramp:
    push    {r4, r5, r6, r7, lr}    @ F0B5
    sub     sp, #20                 @ 85B0
    adds    r2, r0, #0              @ 021C
    adds    r7, r1, #0              @ 0F1C
    ldr     r3, =0x080300B1         @ 0x080300A8 + 8, Thumb bit
    bx      r3

    .pool
    .end
