/*
 * Slate — the direct integration provider.
 *
 * DESIGN.md ADR-3, §5.4 (this adapter), §5.1 (the provider boundary), §5.2
 * (normalized snapshots), §5.3 (semantic actions), §4.1 (`POST /direct/state`),
 * §4.2 (`provider_attach`, `action`, `action_result`).
 *
 * §5.4 calls this "the smallest useful interoperability path": a script or
 * Node-RED flow publishes normalized state over HTTP and receives semantic
 * actions over the device WebSocket, with no broker, cloud service or companion
 * process anywhere in it. It is also the reference implementation of the
 * provider contract, and that is the more important of its two jobs — ADR-3's
 * claim that the runtime is provider-neutral is only worth anything if a second
 * provider exists to keep the first one honest, and this one exists a milestone
 * before Home Assistant does.
 *
 * The component owns three things and deliberately not a fourth:
 *
 *   publication   `POST /api/v1/direct/state` parses §5.2 and hands the result
 *                 to slate_state_publish(), which is where the three refusals
 *                 §5.4 names are decided for every provider rather than for
 *                 this route.
 *   status        §5.4's `degraded` with no attached consumer, `online` with
 *                 one, and `offline` while the station is down. §5.2 makes
 *                 those distinctions load-bearing: `degraded` does not stale
 *                 anything, so a publish-only script keeps a fresh dashboard
 *                 with no WebSocket client at all; `offline` does, so a Wi-Fi
 *                 outage cannot leave a direct tile looking current.
 *   dispatch      the `action` frame, and the `action_result` that answers it.
 *
 *   NOT the bus   §5.3's optimistic update, its pending marker and its 3 s
 *                 revert belong to the common core (#18). A private copy here
 *                 is exactly what ADR-3 exists to prevent, and it would be the
 *                 copy the Home Assistant adapter then had to disagree with.
 */

#pragma once

#include <stdbool.h>
#include <stdint.h>

#include "esp_err.h"

#include "slate_action.h"

#ifdef __cplusplus
extern "C" {
#endif

/**
 * @brief One semantic action to be carried to the attached consumer (§5.3).
 *
 * As much of §5.3's request as version 1 has a use for: an action carries
 * nothing, a boolean or a number. `params` in the frame preserves that type as
 * `{}`, `{"value": true}` or `{"value": n}`.
 *
 * The neutral request type is #18's to define, along with the routing and the
 * capability check that precedes it. This is the narrow thing the bus calls
 * once it has decided that this provider is the one — not a second bus.
 */
typedef struct {
    const char *resource;
    slate_action_t action;
    slate_action_value_type_t value_type;
    union {
        bool boolean;
        int32_t number;
    } value;
} slate_direct_action_t;
/**
 * @brief Register the provider, its route and its WebSocket attachment.
 *
 * Call after slate_state_init(), slate_api_init() and slate_ws_init(). The
 * provider registers with the store even when the route cannot be added, so a
 * configuration binding `direct` still resolves (§3.3) instead of presenting
 * SLATE_PRESENT_MISSING_PROVIDER on a panel whose HTTP server merely ran out of
 * handler slots.
 */
esp_err_t slate_direct_init(void);

/**
 * @brief Attach the provider to the Wi-Fi lifecycle.
 *
 * Call after slate_wifi_init(), once the default event loop and station exist.
 * A station loss marks direct resources stale and fails pending actions; a
 * recovery restores `online` when an action consumer is still attached, or
 * `degraded` when the provider is publish-only. Neither transition rebuilds
 * the UI tree.
 */
esp_err_t slate_direct_start(void);

/**
 * @brief Send one action to the attached consumer (§5.4).
 *
 * `id` is the caller's correlation id and is echoed in the `action_result` that
 * answers it; this component neither allocates nor remembers it, because the
 * table of what is still outstanding is the action bus's (#18).
 *
 * ESP_ERR_INVALID_STATE when no consumer is attached, which is §5.4's "new
 * actions fail immediately rather than waiting three seconds" and is why this
 * reports failure by return value rather than through the result callback.
 * ESP_ERR_NO_MEM when the consumer is a full queue behind, ESP_ERR_INVALID_ARG
 * for an unknown action or a malformed resource id, and ESP_ERR_INVALID_SIZE
 * for a resource id whose frame will not fit one — the transport owns that
 * ceiling, so there is not a second copy of it here to drift out of step.
 *
 * Safe from any task.
 */
esp_err_t slate_direct_dispatch(uint32_t id, const slate_direct_action_t *action);

#ifdef SLATE_DIRECT_SELFTEST

/**
 * @brief Check the direct provider's status changes and its refusals of bad
 * actions on the device.
 *
 * Development verifier for #74, called by main only when built with
 * `-DSLATE_DIRECT_SELFTEST=1`. It binds a fixture resource set and checks the
 * status transitions (consumer attachment, station loss and recovery, and the
 * stale and fresh state that follow them), the immediate failure of a bus
 * action with no consumer, and the refusal of an action without a resource or
 * with an invalid value type. It also arms one demonstration action that a
 * consumer receives two seconds after attaching, and logs PASS/FAIL per case.
 * ESP_FAIL if any case failed.
 *
 * It binds its fixture resources in place of a configuration, but main starts
 * the UI right after it, and slate_ui_init() replaces the whole binding set
 * with the stored configuration's, so on a panel whose UI starts the fixture
 * does not outlive boot. To publish from an external `curl` or tools/direct,
 * bind the resources through the public configuration API; this knob remains
 * for the component-level checks above.
 */
esp_err_t slate_direct_selftest(void);

#endif

#ifdef __cplusplus
}
#endif
