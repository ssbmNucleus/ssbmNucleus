# Combo Video tracked camera hook (C2 insert at 0x8002A74C, the epilogue of
# Camera_8002A4AC; that function runs in the camera's render callback every
# rendered frame, also while game logic is held; r30 = the camera's CObj).
#
# It plays a camera table computed ahead from the replay's fighter positions
# (tracker/video/combo_video/tracked.py): for each dump slot in
# [first, first + count) it sets the CObj's eye, interest and fov to a step
# of the table, interpolated linearly between steps `stride` slots apart (a
# long clip uses a stride above 1 to fit), and holds game logic (the retail
# debug freeze bit, 0x80479D68 bit 0) on the slots in [hold_from, hold_to):
# the freeze. The game's own camera state is never written, so the replay
# stays in sync.
#
# The dump slot it is rendering: after GO, the match frame counter
# (0x8046B6C4, Slippi frame - 1) + 122, plus the frames held so far. Some stages
# render the camera more than once a frame (Fountain of Dreams: twice, its
# water), so the hook counts its calls per logic frame (k, measured on the
# frame before) and a held frame is k calls. Before GO the counter stands
# still: there the slot is calls - 2, right for one call a frame.
# The data block is filled per clip; the table follows it.
.set FC, 0x8046B6C4
.set PAUSE, 0x80479D68
.set SetInterest, 0x80368718
.set SetEye, 0x803687F0
.set SetFov, 0x80369BEC
.set STEP, 28
.set SLOT_OFFSET, 122

hook:
    stwu r1, -0x60(r1)
    mflr r0
    stw r0, 0x64(r1)
    stmw r26, 0x48(r1)
    bl data_end
data:
    .long 0                         # 0x00 calls (before GO: the clock)
    .long 0                         # 0x04 the frame counter on the last call
    .long 0                         # 0x08 first slot
    .long 0                         # 0x0C count (slots)
    .long 0                         # 0x10 1 while we hold the freeze bit
    .long 1                         # 0x14 stride (slots per table step)
    .long 0                         # 0x18 hold from (slot index in the clip)
    .long 0                         # 0x1C hold to (exclusive)
    .long 0x43300000, 0x80000000    # 0x20 int -> double magic
    .long 0                         # 0x28 calls since the frame counter moved
    .long 1                         # 0x2C calls a frame (k)
    .long 0                         # 0x30 frames held so far
    .long 0                         # 0x34 1 if this logic frame was held
table:
    .space TABLE_BYTES              # 0x38 steps: eye xyz, interest xyz, fov
data_end:
    mflr r31
    lwz r4, 0(r31)
    addi r4, r4, 1
    stw r4, 0(r31)                  # calls
    lis r5, FC@ha
    lwz r5, FC@l(r5)                # the match frame counter: 0 until GO
    cmpwi r5, 1
    bge 1f
    addi r4, r4, -2                 # before GO: slot = calls - 2
    b 6f
1:
    lwz r6, 4(r31)
    lwz r7, 0x28(r31)
    cmpw r5, r6
    beq 5f
    lwz r8, 0x34(r31)               # a new logic frame: was the last one held?
    cmpwi r8, 0
    beq 2f
    lwz r9, 0x2C(r31)
    addi r8, r7, -1
    divw r8, r8, r9                 # the frames it was held
    lwz r9, 0x30(r31)
    add r9, r9, r8
    stw r9, 0x30(r31)
    li r8, 0
    stw r8, 0x34(r31)
    b 4f
2:
    cmpwi r6, 1                     # calls a frame, from a frame that ran normally
    blt 4f
    cmpwi r7, 1
    blt 4f
    stw r7, 0x2C(r31)
4:
    stw r5, 4(r31)
    li r7, 0
5:
    addi r7, r7, 1
    stw r7, 0x28(r31)
    addi r7, r7, -1
    lwz r9, 0x2C(r31)
    divw r7, r7, r9                 # frames rendered since this logic frame began
    addi r4, r5, SLOT_OFFSET
    lwz r9, 0x30(r31)
    add r4, r4, r9
    add r4, r4, r7                  # the dump slot this render lands in
6:
    lwz r5, 8(r31)
    subf r4, r5, r4                 # its index in the clip
    cmpwi r4, 0
    blt release
    lwz r5, 0x0C(r31)
    cmpw r4, r5
    bge release
    lis r5, PAUSE@ha
    lbz r6, PAUSE@l(r5)
    lwz r7, 0x18(r31)
    cmpw r4, r7
    blt 2f
    lwz r7, 0x1C(r31)
    cmpw r4, r7
    bge 2f
    ori r6, r6, 1                   # hold the game on the next frame
    stb r6, PAUSE@l(r5)
    li r0, 1
    stw r0, 0x10(r31)
    stw r0, 0x34(r31)
    b 3f
2:
    lwz r0, 0x10(r31)
    cmpwi r0, 0
    beq 3f
    rlwinm r6, r6, 0, 24, 30        # let it go
    stb r6, PAUSE@l(r5)
    li r0, 0
    stw r0, 0x10(r31)
3:
    lwz r7, 0x14(r31)               # stride
    divw r8, r4, r7                 # step
    mullw r9, r8, r7
    subf r9, r9, r4                 # slots past it
    lis r0, 0x4330
    xoris r9, r9, 0x8000
    stw r0, 0x08(r1)
    stw r9, 0x0C(r1)
    xoris r7, r7, 0x8000
    stw r0, 0x10(r1)
    stw r7, 0x14(r1)
    lfd f1, 0x08(r1)
    lfd f2, 0x10(r1)
    lfd f3, 0x20(r31)
    fsub f1, f1, f3
    fsub f2, f2, f3
    fdiv f1, f1, f2
    frsp f1, f1                     # t = slots past the step / stride
    mulli r8, r8, STEP
    addi r8, r8, 0x38
    add r10, r31, r8                # this step; the next is STEP on
    addi r11, r1, 0x18              # the camera: eye 0x18, interest 0x24, fov 0x30
    li r9, 7
    mtctr r9
4:
    lfs f2, 0(r10)
    lfs f3, STEP(r10)
    fsubs f3, f3, f2
    fmadds f2, f3, f1, f2
    stfs f2, 0(r11)
    addi r10, r10, 4
    addi r11, r11, 4
    bdnz 4b
    mr r3, r30
    addi r4, r1, 0x24
    lis r12, SetInterest@h
    ori r12, r12, SetInterest@l
    mtctr r12
    bctrl
    mr r3, r30
    addi r4, r1, 0x18
    lis r12, SetEye@h
    ori r12, r12, SetEye@l
    mtctr r12
    bctrl
    mr r3, r30
    lfs f1, 0x30(r1)
    lis r12, SetFov@h
    ori r12, r12, SetFov@l
    mtctr r12
    bctrl
    b done
release:
    lwz r0, 0x10(r31)
    cmpwi r0, 0
    beq done
    lis r5, PAUSE@ha
    lbz r6, PAUSE@l(r5)
    rlwinm r6, r6, 0, 24, 30
    stb r6, PAUSE@l(r5)
    li r0, 0
    stw r0, 0x10(r31)
done:
    lmw r26, 0x48(r1)
    lwz r0, 0x64(r1)
    mtlr r0
    addi r1, r1, 0x60
    lwz r0, 0x3C(r1)                # the instruction the hook replaced
