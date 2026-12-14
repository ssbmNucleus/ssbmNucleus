# Combo Video camera hook: C2 insert at 0x8002A74C, the shared epilogue of
# Camera_8002A4AC (the per-frame "apply the camera to its CObj" function,
# r30 = the CObj). After the game has set its own camera for the frame, this
# reads the CObj's eye and interest, and while the match frame counter is in
# [start, end] replaces them with the game's view moved by an eased offset:
# pan the interest, orbit the eye around it (yaw), scale the distance
# (zoom) and lift the eye. The game's own camera state is never written, so
# its next frame is unaffected. The data block is filled per clip.
.set FRAME_COUNT, 0x8046B6C4
.set GetInterest, 0x803686AC
.set GetEye, 0x80368784
.set SetInterest, 0x80368718
.set SetEye, 0x803687F0

hook:
    stwu r1, -0x80(r1)
    mflr r0
    stw r0, 0x84(r1)
    stmw r28, 0x70(r1)
    bl data_end
data:
    .long 0                         # 0x00 enabled
    .float 0.0, 0.0                 # 0x04 start, 0x08 end (frame counter)
    .float 1.0, 1.0                 # 0x0C zoom at start, at end
    .float 0.0, 0.0                 # 0x14 pan x
    .float 0.0, 0.0                 # 0x1C pan y
    .float 0.0, 0.0                 # 0x24 yaw (radians)
    .float 0.0, 0.0                 # 0x2C lift (eye height, world units)
    .float 3.0, 2.0, 1.0, 0.0       # 0x34 constants
    .float 0.16666667, 0.0083333333, 0.00019841270, 0.5, 0.041666668, 0.0013888889  # 0x44
    .long 0                         # 0x5C run count
    .long 0x43300000, 0x80000000    # 0x60 int -> double magic
data_end:
    mflr r31
    lwz r4, 0x5C(r31)               # the clock: frames this hook has run
    addi r4, r4, 1
    lis r5, FRAME_COUNT@ha
    lwz r5, FRAME_COUNT@l(r5)       # the match's frame counter: 0 until GO
    cmpwi r5, 2
    blt keep_clock
    addi r4, r5, 124                # after GO, pinned to it (clock = dump slot + 2 = Slippi frame + 123)
keep_clock:
    stw r4, 0x5C(r31)
    lwz r3, 0(r31)
    cmpwi r3, 0
    beq done
    xoris r4, r4, 0x8000
    stw r4, 0x0C(r1)
    lis r0, 0x4330
    stw r0, 0x08(r1)
    lfd f1, 0x08(r1)
    lfd f2, 0x60(r31)
    fsub f1, f1, f2
    frsp f1, f1
    lfs f2, 0x04(r31)
    lfs f3, 0x08(r31)
    fcmpu cr0, f1, f2
    blt done
    fcmpu cr0, f1, f3
    bgt done
    fsubs f4, f3, f2
    lfs f5, 0x40(r31)
    fcmpu cr0, f4, f5
    ble t_zero
    fsubs f1, f1, f2
    fdivs f1, f1, f4
    b have_t
t_zero:
    fmr f1, f5
have_t:
    lfs f2, 0x34(r31)
    lfs f3, 0x38(r31)
    fnmsubs f4, f3, f1, f2          # 3 - 2t
    fmuls f5, f1, f1                # t^2
    fmuls f6, f5, f4                # u = smoothstep(t)
    lfs f2, 0x0C(r31)
    lfs f3, 0x10(r31)
    fsubs f3, f3, f2
    fmadds f2, f3, f6, f2
    stfs f2, 0x14(r1)               # zoom
    lfs f2, 0x14(r31)
    lfs f3, 0x18(r31)
    fsubs f3, f3, f2
    fmadds f2, f3, f6, f2
    stfs f2, 0x18(r1)               # pan x
    lfs f2, 0x1C(r31)
    lfs f3, 0x20(r31)
    fsubs f3, f3, f2
    fmadds f2, f3, f6, f2
    stfs f2, 0x1C(r1)               # pan y
    lfs f2, 0x24(r31)
    lfs f3, 0x28(r31)
    fsubs f3, f3, f2
    fmadds f2, f3, f6, f2
    stfs f2, 0x20(r1)               # yaw
    lfs f2, 0x2C(r31)
    lfs f3, 0x30(r31)
    fsubs f3, f3, f2
    fmadds f2, f3, f6, f2
    stfs f2, 0x24(r1)               # lift
    mr r3, r30
    addi r4, r1, 0x30
    lis r12, GetInterest@h
    ori r12, r12, GetInterest@l
    mtctr r12
    bctrl
    mr r3, r30
    addi r4, r1, 0x40
    lis r12, GetEye@h
    ori r12, r12, GetEye@l
    mtctr r12
    bctrl
    lfs f1, 0x40(r1)
    lfs f2, 0x30(r1)
    fsubs f1, f1, f2                # Dx
    lfs f3, 0x44(r1)
    lfs f4, 0x34(r1)
    fsubs f3, f3, f4                # Dy
    lfs f5, 0x48(r1)
    lfs f6, 0x38(r1)
    fsubs f5, f5, f6                # Dz
    lfs f7, 0x20(r1)                # yaw
    fmuls f8, f7, f7
    lfs f9, 0x4C(r31)
    lfs f10, 0x48(r31)
    fnmsubs f9, f9, f8, f10
    lfs f10, 0x44(r31)
    fmsubs f9, f9, f8, f10
    lfs f10, 0x3C(r31)
    fmadds f9, f9, f8, f10
    fmuls f9, f9, f7                # sin(yaw)
    lfs f11, 0x58(r31)
    lfs f12, 0x54(r31)
    fnmsubs f11, f11, f8, f12
    lfs f12, 0x50(r31)
    fmsubs f11, f11, f8, f12
    fmadds f11, f11, f8, f10        # cos(yaw)
    fmuls f12, f5, f9
    fmsubs f12, f1, f11, f12        # Dx' = Dx cos - Dz sin
    fmuls f13, f5, f11
    fmadds f13, f1, f9, f13         # Dz' = Dx sin + Dz cos
    lfs f0, 0x14(r1)                # zoom
    fmuls f12, f12, f0
    fmuls f3, f3, f0
    fmuls f13, f13, f0
    lfs f0, 0x24(r1)                # lift
    fadds f3, f3, f0
    lfs f1, 0x30(r1)
    lfs f0, 0x18(r1)
    fadds f1, f1, f0
    stfs f1, 0x30(r1)               # interest x + pan x
    lfs f2, 0x34(r1)
    lfs f0, 0x1C(r1)
    fadds f2, f2, f0
    stfs f2, 0x34(r1)               # interest y + pan y
    lfs f4, 0x38(r1)
    fadds f12, f1, f12
    stfs f12, 0x40(r1)
    fadds f3, f2, f3
    stfs f3, 0x44(r1)
    fadds f13, f4, f13
    stfs f13, 0x48(r1)
    mr r3, r30
    addi r4, r1, 0x30
    lis r12, SetInterest@h
    ori r12, r12, SetInterest@l
    mtctr r12
    bctrl
    mr r3, r30
    addi r4, r1, 0x40
    lis r12, SetEye@h
    ori r12, r12, SetEye@l
    mtctr r12
    bctrl
done:
    lmw r28, 0x70(r1)
    lwz r0, 0x84(r1)
    mtlr r0
    addi r1, r1, 0x80
    lwz r0, 0x3C(r1)                # the instruction the hook replaced
