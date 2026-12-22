#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "SWAMN_ErrorLed.h"

#define TEST_CHECK(cond)                                                       \
  do {                                                                         \
    if (!(cond)) {                                                             \
      fprintf(stderr, "FAIL at %s:%d: %s\n", __FILE__, __LINE__, #cond);       \
      assert(cond);                                                            \
      return 1;                                                                \
    }                                                                          \
  } while (0)

static uint32_t calcCycleDurationMs(const SwamnErrorDef &def) {
  if (def.id == ERR_NONE) return 0U;
  uint32_t total = 0U;
  total += (uint32_t)def.group * SwamnErrorLedScheduler::LONG_ON_MS;
  if (def.group > 1U) {
    total += (uint32_t)(def.group - 1U) * SwamnErrorLedScheduler::LONG_OFF_MS;
  }
  total += SwamnErrorLedScheduler::GROUP_GAP_MS;
  total += (uint32_t)def.subcode * SwamnErrorLedScheduler::SHORT_ON_MS;
  if (def.subcode > 1U) {
    total += (uint32_t)(def.subcode - 1U) * SwamnErrorLedScheduler::SHORT_OFF_MS;
  }
  total += SwamnErrorLedScheduler::INTER_GAP_MS;
  return total;
}

static uint8_t expectedColorForGroup(uint8_t group) {
  switch (group) {
    case 1: return SWAMN_RGB_RED;
    case 2: return SWAMN_RGB_YELLOW;
    case 3: return SWAMN_RGB_MAGENTA;
    case 4: return SWAMN_RGB_CYAN;
    case 5: return SWAMN_RGB_WHITE;
    default: return SWAMN_RGB_OFF;
  }
}

static int testMetadataAndUniqueness() {
  TEST_CHECK(SWAMN_ERR_COUNT == 35);
  TEST_CHECK(SWAMN_ERR_COUNT < 64); // uint64_t bitmask capacity (bits 1..34)

  const SwamnErrorDef &noneDef = swamnGetErrorDef(ERR_NONE);
  TEST_CHECK(noneDef.id == ERR_NONE);
  TEST_CHECK(noneDef.group == 0U && noneDef.subcode == 0U);
  TEST_CHECK(strcmp(noneDef.name, "ERR_NONE") == 0);

  // Out-of-range lookup safely falls back to ERR_NONE
  TEST_CHECK(swamnGetErrorDef(255U).id == ERR_NONE);

  bool boatPatterns[6][8];
  bool remotePatterns[6][8];
  memset(boatPatterns, 0, sizeof(boatPatterns));
  memset(remotePatterns, 0, sizeof(remotePatterns));

  uint8_t boatCount = 0U;
  uint8_t remoteCount = 0U;
  uint64_t seenMask = 0ULL;

  for (uint8_t id = 1U; id < SWAMN_ERR_COUNT; id++) {
    const SwamnErrorDef &d = swamnGetErrorDef(id);
    TEST_CHECK(d.id == id);
    TEST_CHECK(d.group >= 1U && d.group <= 5U);
    TEST_CHECK(d.subcode >= 1U && d.subcode <= 7U);
    TEST_CHECK(d.color == expectedColorForGroup(d.group));
    TEST_CHECK(d.prio <= PRIO_PROTOCOL);
    TEST_CHECK(d.boardMask == BOARD_BOAT || d.boardMask == BOARD_REMOTE || d.boardMask == BOARD_BOTH);
    TEST_CHECK(d.name != nullptr && strncmp(d.name, "ERR_", 4) == 0);

    // Bitmask non-aliasing
    const uint64_t bit = ((uint64_t)1ULL << id);
    TEST_CHECK(bit != 0ULL);
    TEST_CHECK((seenMask & bit) == 0ULL);
    seenMask |= bit;

    // Transient hold must exceed full blink cycle duration
    if (d.defaultHoldMs > 0U) {
      uint32_t cycleMs = calcCycleDurationMs(d);
      TEST_CHECK((uint32_t)d.defaultHoldMs > cycleMs);
    }

    if (d.boardMask & BOARD_BOAT) {
      TEST_CHECK(!boatPatterns[d.group][d.subcode]);
      boatPatterns[d.group][d.subcode] = true;
      boatCount++;
    }
    if (d.boardMask & BOARD_REMOTE) {
      TEST_CHECK(!remotePatterns[d.group][d.subcode]);
      remotePatterns[d.group][d.subcode] = true;
      remoteCount++;
    }
  }

  TEST_CHECK(boatCount == 25U);
  TEST_CHECK(remoteCount == 22U);
  return 0;
}

static int testSingleErrorExactCadence() {
  SwamnErrorLedScheduler sched;

  // Idle check
  SwamnLedOutput out = sched.update(1000U);
  TEST_CHECK(!out.overrideActive);
  TEST_CHECK(!out.monoOn);
  TEST_CHECK(out.rgbMask == SWAMN_RGB_OFF);
  TEST_CHECK(out.activeErrorId == ERR_NONE);
  TEST_CHECK(out.activeCount == 0U);

  // Test ERR_RADIO_TX_FAIL (3 - 2, Magenta) with a long enough hold to loop cleanly
  const uint32_t t0 = 10000U;
  const SwamnErrorDef &def = swamnGetErrorDef(ERR_RADIO_TX_FAIL);
  const uint32_t cycleMs = calcCycleDurationMs(def); // 3110 ms
  TEST_CHECK(cycleMs == 3110U);

  sched.triggerTransient(ERR_RADIO_TX_FAIL, t0, 7000U);

  // Verify millisecond-by-millisecond over 2 full cycles (0 .. 2*3110 - 1)
  for (uint32_t dt = 0U; dt < cycleMs * 2U; dt++) {
    uint32_t inCycle = dt % cycleMs;
    bool expectedOn = false;
    if (inCycle < 350U) expectedOn = true;                               // Long 1 ON
    else if (inCycle < 530U) expectedOn = false;                         // Long 1 OFF
    else if (inCycle < 880U) expectedOn = true;                          // Long 2 ON
    else if (inCycle < 1060U) expectedOn = false;                        // Long 2 OFF
    else if (inCycle < 1410U) expectedOn = true;                         // Long 3 ON
    else if (inCycle < 1810U) expectedOn = false;                        // Group gap (400 ms)
    else if (inCycle < 1930U) expectedOn = true;                         // Short 1 ON
    else if (inCycle < 2090U) expectedOn = false;                        // Short 1 OFF
    else if (inCycle < 2210U) expectedOn = true;                         // Short 2 ON
    else expectedOn = false;                                             // Inter gap (900 ms)

    out = sched.update(t0 + dt);
    TEST_CHECK(out.overrideActive);
    TEST_CHECK(out.activeErrorId == ERR_RADIO_TX_FAIL);
    TEST_CHECK(out.activeCount == 1U);
    TEST_CHECK(out.monoOn == expectedOn);
    TEST_CHECK(out.rgbMask == (expectedOn ? SWAMN_RGB_MAGENTA : SWAMN_RGB_OFF));
  }

  // Also check 4-7 (ERR_COMPASS_CAL_FAIL, Cyan) persistent-like cadence boundaries
  sched.clearAll();
  sched.setPersistent(ERR_COMPASS_CAL_FAIL, true);
  const uint32_t calCycle = calcCycleDurationMs(swamnGetErrorDef(ERR_COMPASS_CAL_FAIL));
  TEST_CHECK(calCycle == (4U * 350U + 3U * 180U + 400U + 7U * 120U + 6U * 160U + 900U));

  uint32_t t = 500U;
  uint32_t offToOnEdges = 0U;
  bool prevOn = false;
  for (uint32_t dt = 0U; dt < calCycle; dt++) {
    out = sched.update(t + dt);
    TEST_CHECK(out.overrideActive);
    TEST_CHECK(out.activeErrorId == ERR_COMPASS_CAL_FAIL);
    if (out.monoOn) {
      TEST_CHECK(out.rgbMask == SWAMN_RGB_CYAN);
    } else {
      TEST_CHECK(out.rgbMask == SWAMN_RGB_OFF);
    }
    if (out.monoOn && !prevOn) offToOnEdges++;
    prevOn = out.monoOn;
  }
  TEST_CHECK(offToOnEdges == (4U + 7U));

  // Next ms wraps cleanly back into Long 1 ON
  out = sched.update(t + calCycle);
  TEST_CHECK(out.overrideActive && out.monoOn && out.rgbMask == SWAMN_RGB_CYAN);
  TEST_CHECK(out.activeErrorId == ERR_COMPASS_CAL_FAIL);

  return 0;
}

static int testMultiErrorPriorityAndRoundRobin() {
  SwamnErrorLedScheduler sched;

  // Activate in scrambled order across priorities:
  //   ERR_PKT_MALFORMED  (id=30, prio=3)
  //   ERR_LINK_LOST      (id=16, prio=2)
  //   ERR_COMPASS_FAIL   (id=9,  prio=1)
  //   ERR_GEOFENCE_BREACH(id=3,  prio=0)
  //   ERR_ESTOP_LATCHED  (id=1,  prio=0)
  sched.setPersistent(ERR_PKT_MALFORMED, true);
  sched.setPersistent(ERR_LINK_LOST, true);
  sched.setPersistent(ERR_COMPASS_FAIL, true);
  sched.setPersistent(ERR_GEOFENCE_BREACH, true);
  sched.setPersistent(ERR_ESTOP_LATCHED, true);

  const uint8_t expectedOrder[5] = {
    ERR_ESTOP_LATCHED,
    ERR_GEOFENCE_BREACH,
    ERR_COMPASS_FAIL,
    ERR_LINK_LOST,
    ERR_PKT_MALFORMED
  };

  uint32_t t = 100U;
  // Run 2 full round-robin passes
  for (int pass = 0; pass < 2; pass++) {
    for (int idx = 0; idx < 5; idx++) {
      const uint8_t eid = expectedOrder[idx];
      const uint32_t dur = calcCycleDurationMs(swamnGetErrorDef(eid));
      for (uint32_t dt = 0U; dt < dur; dt++) {
        SwamnLedOutput out = sched.update(t++);
        TEST_CHECK(out.overrideActive);
        TEST_CHECK(out.activeCount == 5U);
        TEST_CHECK(out.activeErrorId == eid);
      }
    }
  }

  // Now test mid-cycle trigger of a higher-priority fault:
  // Only ERR_LINK_LOST (prio 2) is active and halfway through its pattern;
  // trigger ERR_ESTOP_LATCHED (prio 0). ERR_LINK_LOST must finish its cycle,
  // then ERR_ESTOP_LATCHED enters at the cycle boundary.
  sched.clearAll();
  sched.setPersistent(ERR_LINK_LOST, true);
  t = 2000U;
  SwamnLedOutput out = sched.update(t);
  TEST_CHECK(out.activeErrorId == ERR_LINK_LOST);

  const uint32_t linkDur = calcCycleDurationMs(swamnGetErrorDef(ERR_LINK_LOST));
  for (uint32_t dt = 1U; dt < linkDur / 2U; dt++) {
    out = sched.update(t + dt);
    TEST_CHECK(out.activeErrorId == ERR_LINK_LOST);
  }
  sched.setPersistent(ERR_ESTOP_LATCHED, true);
  for (uint32_t dt = linkDur / 2U; dt < linkDur; dt++) {
    out = sched.update(t + dt);
    TEST_CHECK(out.activeErrorId == ERR_LINK_LOST);
    TEST_CHECK(out.activeCount == 2U);
  }
  // Exact cycle boundary -> transitions to ERR_ESTOP_LATCHED
  out = sched.update(t + linkDur);
  TEST_CHECK(out.activeErrorId == ERR_ESTOP_LATCHED);
  TEST_CHECK(out.monoOn);
  TEST_CHECK(out.rgbMask == SWAMN_RGB_RED);

  // Triggering from idle enters immediately
  sched.clearAll();
  sched.triggerTransient(ERR_CMD_REJECTED, 5000U);
  out = sched.update(5000U);
  TEST_CHECK(out.overrideActive && out.activeErrorId == ERR_CMD_REJECTED && out.monoOn);

  return 0;
}

static int testTransientNonTruncationAndGuaranteedCycle() {
  SwamnErrorLedScheduler sched;

  // 1) Transient with hold shorter than its own cycle (1000 ms < 3110 ms for 3-2)
  //    Must NOT abort mid-pattern; must finish full 3110 ms cycle and expire at boundary.
  uint32_t t0 = 1000U;
  const uint32_t txCycle = calcCycleDurationMs(swamnGetErrorDef(ERR_RADIO_TX_FAIL)); // 3110 ms
  sched.triggerTransient(ERR_RADIO_TX_FAIL, t0, 1000U);

  for (uint32_t dt = 0U; dt < txCycle; dt++) {
    SwamnLedOutput out = sched.update(t0 + dt);
    TEST_CHECK(out.overrideActive);
    TEST_CHECK(out.activeErrorId == ERR_RADIO_TX_FAIL);
    TEST_CHECK(out.activeCount == 1U);
  }
  // At exact cycle boundary (t0 + 3110), transient expires and goes idle
  SwamnLedOutput out = sched.update(t0 + txCycle);
  TEST_CHECK(!out.overrideActive);
  TEST_CHECK(!out.monoOn);
  TEST_CHECK(out.rgbMask == SWAMN_RGB_OFF);
  TEST_CHECK(out.activeErrorId == ERR_NONE);
  TEST_CHECK(out.activeCount == 0U);

  // 2) Guaranteed 1-cycle display behind a higher-priority persistent fault:
  //    ERR_ESTOP_LATCHED (prio 0, cycle 1930 ms) is active; trigger ERR_CLI_CMD_UNKNOWN
  //    (prio 3, cycle 5290 ms) with short hold = 800 ms.
  //    After 1930 ms (hold already elapsed at 800 ms!), ERR_CLI_CMD_UNKNOWN must still
  //    be active and MUST play its entire 5290 ms cycle before expiring!
  sched.clearAll();
  t0 = 10000U;
  const uint32_t estopCycle = calcCycleDurationMs(swamnGetErrorDef(ERR_ESTOP_LATCHED)); // 1930 ms
  const uint32_t cliCycle   = calcCycleDurationMs(swamnGetErrorDef(ERR_CLI_CMD_UNKNOWN)); // 5290 ms
  sched.setPersistent(ERR_ESTOP_LATCHED, true);
  sched.triggerTransient(ERR_CLI_CMD_UNKNOWN, t0, 800U);

  uint32_t t = t0;
  for (uint32_t dt = 0U; dt < estopCycle; dt++) {
    out = sched.update(t++);
    TEST_CHECK(out.activeErrorId == ERR_ESTOP_LATCHED);
    TEST_CHECK(out.activeCount == 2U);
    TEST_CHECK(sched.isActive(ERR_CLI_CMD_UNKNOWN, t));
  }
  // Now ERR_CLI_CMD_UNKNOWN must play its full cycle
  for (uint32_t dt = 0U; dt < cliCycle; dt++) {
    out = sched.update(t++);
    TEST_CHECK(out.activeErrorId == ERR_CLI_CMD_UNKNOWN);
    TEST_CHECK(out.activeCount == 2U);
  }
  // At end of ERR_CLI_CMD_UNKNOWN's cycle, it expires cleanly and returns to ERR_ESTOP_LATCHED
  out = sched.update(t);
  TEST_CHECK(out.activeErrorId == ERR_ESTOP_LATCHED);
  TEST_CHECK(out.activeCount == 1U);
  TEST_CHECK(!sched.isActive(ERR_CLI_CMD_UNKNOWN, t));

  // 3) Default hold expiry at cycle boundary (ERR_DRIVE_WATCHDOG defaultHoldMs = 5500, cycle = 3170)
  //    Cycle 1: 0..3170 (< 5500 -> continues)
  //    Cycle 2: 3170..6340 (>= 5500 at 6340 -> expires at cycle 2 boundary!)
  sched.clearAll();
  t0 = 50000U;
  const uint32_t wdgCycle = calcCycleDurationMs(swamnGetErrorDef(ERR_DRIVE_WATCHDOG)); // 3170 ms
  TEST_CHECK(wdgCycle == 3170U);
  sched.triggerTransient(ERR_DRIVE_WATCHDOG, t0);
  for (uint32_t dt = 0U; dt < wdgCycle * 2U; dt++) {
    out = sched.update(t0 + dt);
    TEST_CHECK(out.overrideActive);
    TEST_CHECK(out.activeErrorId == ERR_DRIVE_WATCHDOG);
  }
  out = sched.update(t0 + wdgCycle * 2U);
  TEST_CHECK(!out.overrideActive);
  TEST_CHECK(out.activeErrorId == ERR_NONE);
  TEST_CHECK(out.activeCount == 0U);

  return 0;
}

static int testPersistentClearAndImmediateRestore() {
  SwamnErrorLedScheduler sched;

  // 1) Clearing sole persistent fault mid-pulse immediately transitions overrideActive true -> false
  sched.setPersistent(ERR_TILT_SAFETY, true);
  SwamnLedOutput out = sched.update(100U);
  TEST_CHECK(out.overrideActive && out.monoOn && out.rgbMask == SWAMN_RGB_RED);
  TEST_CHECK(out.activeErrorId == ERR_TILT_SAFETY);

  // Advance 50 ms (still in PHASE_LONG_ON), then clear persistent fault
  out = sched.update(150U);
  TEST_CHECK(out.overrideActive && out.monoOn);

  sched.setPersistent(ERR_TILT_SAFETY, false);
  out = sched.update(150U);
  TEST_CHECK(!out.overrideActive);
  TEST_CHECK(!out.monoOn);
  TEST_CHECK(out.rgbMask == SWAMN_RGB_OFF);
  TEST_CHECK(out.activeErrorId == ERR_NONE);
  TEST_CHECK(out.activeCount == 0U);

  // 2) Clearing curErr mid-cycle when another fault is active immediately advances
  sched.setPersistent(ERR_ESTOP_LATCHED, true);
  sched.setPersistent(ERR_GPS_NO_DATA, true);
  out = sched.update(200U);
  TEST_CHECK(out.activeErrorId == ERR_ESTOP_LATCHED);
  TEST_CHECK(out.activeCount == 2U);

  sched.clear(ERR_ESTOP_LATCHED);
  out = sched.update(220U);
  TEST_CHECK(out.overrideActive);
  TEST_CHECK(out.activeErrorId == ERR_GPS_NO_DATA);
  TEST_CHECK(out.activeCount == 1U);
  TEST_CHECK(out.monoOn && out.rgbMask == SWAMN_RGB_CYAN);

  // 3) clearAll() immediately restores idle
  sched.triggerTransient(ERR_CMD_REJECTED, 220U);
  TEST_CHECK(sched.activeCount(220U) == 2U);
  sched.clearAll();
  out = sched.update(225U);
  TEST_CHECK(!out.overrideActive && !out.monoOn && out.rgbMask == SWAMN_RGB_OFF);
  TEST_CHECK(out.activeErrorId == ERR_NONE && out.activeCount == 0U);

  return 0;
}

static int testMillisWraparound32Bit() {
  SwamnErrorLedScheduler sched;

  // Start near 32-bit wraparound: 0xFFFFFF00 -> 0x00002000 (span = 0x2100 = 8448 ms)
  const uint32_t tStart = 0xFFFFFF00UL;
  const uint32_t span   = 0x2100UL; // 8448 ms
  const uint32_t txCycle = calcCycleDurationMs(swamnGetErrorDef(ERR_RADIO_TX_FAIL)); // 3110 ms

  // Default hold for ERR_RADIO_TX_FAIL is 5500 ms:
  //   Cycle 1: 0 .. 3110 (< 5500)
  //   Cycle 2: 3110 .. 6220 (>= 5500 at 6220 -> expires cleanly!)
  sched.triggerTransient(ERR_RADIO_TX_FAIL, tStart);

  for (uint32_t dt = 0U; dt < span; dt++) {
    uint32_t now = (uint32_t)(tStart + dt);
    SwamnLedOutput out = sched.update(now);
    if (dt < txCycle * 2U) {
      TEST_CHECK(out.overrideActive);
      TEST_CHECK(out.activeErrorId == ERR_RADIO_TX_FAIL);
      uint32_t inCycle = dt % txCycle;
      bool expectedOn = (inCycle < 350U) ||
                        (inCycle >= 530U && inCycle < 880U) ||
                        (inCycle >= 1060U && inCycle < 1410U) ||
                        (inCycle >= 1810U && inCycle < 1930U) ||
                        (inCycle >= 2090U && inCycle < 2210U);
      TEST_CHECK(out.monoOn == expectedOn);
      TEST_CHECK(out.rgbMask == (expectedOn ? SWAMN_RGB_MAGENTA : SWAMN_RGB_OFF));
    } else {
      TEST_CHECK(!out.overrideActive);
      TEST_CHECK(!out.monoOn);
      TEST_CHECK(out.rgbMask == SWAMN_RGB_OFF);
      TEST_CHECK(out.activeErrorId == ERR_NONE);
      TEST_CHECK(out.activeCount == 0U);
    }
  }

  // Also check signed int32_t boundary (0x7FFFFFF0 -> 0x80001000)
  sched.clearAll();
  const uint32_t tSigned = 0x7FFFFFF0UL;
  sched.triggerTransient(ERR_DRIVE_WATCHDOG, tSigned, 1000U);
  const uint32_t wdgCycle = calcCycleDurationMs(swamnGetErrorDef(ERR_DRIVE_WATCHDOG)); // 2770 ms
  for (uint32_t dt = 0U; dt < wdgCycle; dt++) {
    SwamnLedOutput out = sched.update((uint32_t)(tSigned + dt));
    TEST_CHECK(out.overrideActive && out.activeErrorId == ERR_DRIVE_WATCHDOG);
  }
  SwamnLedOutput out = sched.update((uint32_t)(tSigned + wdgCycle));
  TEST_CHECK(!out.overrideActive && out.activeErrorId == ERR_NONE);

  return 0;
}

static int testBoundaryAndEdgeCases() {
  SwamnErrorLedScheduler sched;

  // Invalid error IDs are safely ignored
  sched.setPersistent(ERR_NONE, true);
  sched.setPersistent(SWAMN_ERR_COUNT, true);
  sched.setPersistent(255U, true);
  sched.triggerTransient(ERR_NONE, 100U, 1000U);
  sched.triggerTransient(SWAMN_ERR_COUNT, 100U, 1000U);
  TEST_CHECK(!sched.isActive(ERR_NONE, 100U));
  TEST_CHECK(!sched.isActive(SWAMN_ERR_COUNT, 100U));
  TEST_CHECK(sched.activeCount(100U) == 0U);

  // Re-triggering a transient error extends its hold window
  sched.triggerTransient(ERR_RADIO_CRC_FRAME, 1000U); // default 5500 -> until 6500
  SwamnLedOutput out = sched.update(1000U);
  TEST_CHECK(out.activeErrorId == ERR_RADIO_CRC_FRAME);
  // Advance to t=5000 (mid-2nd cycle), re-trigger -> until 10500
  out = sched.update(5000U);
  TEST_CHECK(out.activeErrorId == ERR_RADIO_CRC_FRAME);
  sched.triggerTransient(ERR_RADIO_CRC_FRAME, 5000U);
  // At 6800 (past original 6500), it must still be active
  out = sched.update(6800U);
  TEST_CHECK(out.overrideActive && out.activeErrorId == ERR_RADIO_CRC_FRAME);

  // Large time jump (e.g., missed loop for 20 seconds) stays bounded (steps < 64 guard)
  sched.clearAll();
  sched.setPersistent(ERR_IMU_INIT, true);
  out = sched.update(100U);
  TEST_CHECK(out.overrideActive && out.activeErrorId == ERR_IMU_INIT);
  out = sched.update(200000U);
  TEST_CHECK(out.overrideActive && out.activeErrorId == ERR_IMU_INIT);

  return 0;
}

int main() {
  if (testMetadataAndUniqueness() != 0) return 1;
  if (testSingleErrorExactCadence() != 0) return 1;
  if (testMultiErrorPriorityAndRoundRobin() != 0) return 1;
  if (testTransientNonTruncationAndGuaranteedCycle() != 0) return 1;
  if (testPersistentClearAndImmediateRestore() != 0) return 1;
  if (testMillisWraparound32Bit() != 0) return 1;
  if (testBoundaryAndEdgeCases() != 0) return 1;

  printf("PASS: all 7 SWAMN_ErrorLedScheduler test suites succeeded (34 errors, 25 boat, 22 remote).\n");
  return 0;
}
