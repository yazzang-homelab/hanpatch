@ GTA Advance Korean text research bridge -- pager legacy trampoline.
@ ARM7TDMI Thumb. 0x0802AC6C takes one argument, so the shared 8-byte
@ r3-clobbering hook contract applies (the original writes r3 with
@ `adds r3, r0, #0` at 0x0802AC78 before reading it). Re-executes the
@ original first 8 bytes and jumps to 0x0802AC74 (+Thumb 0x0802AC75).

    .syntax unified
    .cpu arm7tdmi
    .thumb
    .text

    .align 2
    .global gta_legacy_pager_tramp
    .thumb_func
gta_legacy_pager_tramp:
    push    {r4, r5, r6, r7, lr}    @ F0B5
    mov     r7, sl                  @ 5746
    mov     r6, r9                  @ 4E46
    mov     r5, r8                  @ 4546
    ldr     r3, =0x0802AC75         @ 0x0802AC6C + 8, Thumb bit
    bx      r3

    .pool
    .end
