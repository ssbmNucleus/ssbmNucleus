# Cinematic camera hook (C2 at 0x8002A74C, the epilogue of Camera_8002A4AC,
# which runs in the camera's render callback every rendered frame, also while
# game logic is frozen; r30 = the camera's CObj).
#
# It plays a per-frame table computed ahead from the replay: for each dump
# slot in [first, first + count), flags and an absolute camera. Flags:
#   bit0  set eye, interest, fov and roll
#   bit1  hold game logic on the next frame (the debug freeze bit at
#         0x80479D68): freeze-frame and slow motion
#   bit2  roll only (puts the roll back after a rolled section)
# Its clock counts rendered frames and is latched once to the match frame
# counter (0x8046B6C4 = 2 -> clock 126), so slot = clock - 2 stays true
# through freezes, which stop that counter but not rendering.
.set FC, 0x8046B6C4
.set PAUSE, 0x80479D68
.set SetInterest, 0x80368718
.set SetEye, 0x803687F0
.set SetFov, 0x80369BEC
.set SetRoll, 0x803699C0
.set ENTRY, 36

hook:
    stwu r1, -0x40(r1)
    mflr r0
    stw r0, 0x44(r1)
    stmw r28, 0x30(r1)
    bl data_end
data:
    .long 0                 # 0x00 clock
    .long 0                 # 0x04 latched
    .long 0                 # 0x08 first slot
    .long 0                 # 0x0C entries
    .long 0                 # 0x10 1 while we hold the freeze bit
table:
    .space TABLE_BYTES      # 0x14 entries: flags, eye[3], interest[3], fov, roll
data_end:
    mflr r31
    lwz r4, 0(r31)
    addi r4, r4, 1
    lwz r6, 4(r31)
    cmpwi r6, 0
    bne 1f
    lis r5, FC@ha
    lwz r5, FC@l(r5)
    cmpwi r5, 2
    bne 1f
    li r4, 126
    li r6, 1
    stw r6, 4(r31)
1:
    stw r4, 0(r31)
    addi r4, r4, -2
    lwz r5, 8(r31)
    subf r4, r5, r4
    cmpwi r4, 0
    blt release
    lwz r5, 0x0C(r31)
    cmpw r4, r5
    bge release
    mulli r4, r4, ENTRY
    addi r4, r4, 0x14
    add r29, r31, r4
    lwz r28, 0(r29)
    lis r5, PAUSE@ha
    lbz r6, PAUSE@l(r5)
    andi. r0, r28, 2
    beq 2f
    ori r6, r6, 1
    stb r6, PAUSE@l(r5)
    li r0, 1
    stw r0, 0x10(r31)
    b 3f
2:
    lwz r0, 0x10(r31)
    cmpwi r0, 0
    beq 3f
    rlwinm r6, r6, 0, 24, 30
    stb r6, PAUSE@l(r5)
    li r0, 0
    stw r0, 0x10(r31)
3:
    andi. r0, r28, 1
    beq 4f
    mr r3, r30
    addi r4, r29, 16
    lis r12, SetInterest@h
    ori r12, r12, SetInterest@l
    mtctr r12
    bctrl
    mr r3, r30
    addi r4, r29, 4
    lis r12, SetEye@h
    ori r12, r12, SetEye@l
    mtctr r12
    bctrl
    mr r3, r30
    lfs f1, 28(r29)
    lis r12, SetFov@h
    ori r12, r12, SetFov@l
    mtctr r12
    bctrl
    b 5f
4:
    andi. r0, r28, 4
    beq done
5:
    mr r3, r30
    lfs f1, 32(r29)
    lis r12, SetRoll@h
    ori r12, r12, SetRoll@l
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
    lmw r28, 0x30(r1)
    lwz r0, 0x44(r1)
    mtlr r0
    addi r1, r1, 0x40
    lwz r0, 0x3C(r1)
