@ GTA Advance Korean text research bridge -- tilemap writer legacy trampoline.
@ ARM7TDMI Thumb. The hooked routine 0x08004A5C takes FOUR arguments
@ (col, row, width, str), so r3 is live; the parent installs the same
@ 16-byte r3-preserving hook front as the HUD hook.
@
@ Re-executes the ORIGINAL first 16 bytes (F0B5 5746 4E46 4546 E0B4 9146
@ 1F1C 4000; none PC-relative) and jumps to 0x08004A6C (+Thumb 0x08004A6D).
@ After `adds r7, r3, #0` the original never reads r3 again before
@ reloading it, but r3 is restored anyway so the replayed state is exact.
@ Reached only from gta_tilemap_bindings.c for non-pack strings.

    .syntax unified
    .cpu arm7tdmi
    .thumb
    .text

    .align 2
    .global gta_legacy_tilemap_tramp
    .thumb_func
gta_legacy_tilemap_tramp:
    push    {r4, r5, r6, r7, lr}    @ F0B5
    mov     r7, sl                  @ 5746
    mov     r6, r9                  @ 4E46
    mov     r5, r8                  @ 4546
    push    {r5, r6, r7}            @ E0B4
    mov     r9, r2                  @ 9146
    adds    r7, r3, #0              @ 1F1C
    lsls    r0, r0, #1              @ 4000
    push    {r3}
    ldr     r3, =0x08004A6D         @ 0x08004A5C + 16, Thumb bit
    mov     ip, r3
    pop     {r3}
    bx      ip

    .pool
    .end
