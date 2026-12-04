# Invariants

Domain rules that hold everywhere in Slate, each enforced by a test it names. A test id is `path::name`: the test's title for a host test, the description its `CHECK` logs for a firmware self-test. Host tests run with the commands in the [testing guide](guides/testing.md); firmware self-tests run on a panel. How to add, retire and number a rule is in the [documentation guide](guides/documentation.md#invariants). Numbers are never reused.

- **1.** An action the resource's capabilities do not allow is refused before it reaches the provider's adapter.
  - `firmware/components/slate_action/slate_action.c::refused capability never reaches adapter`
- **2.** When a provider disconnects, an action still waiting on it fails at once instead of waiting out the timeout; another provider disconnecting leaves it waiting.
  - `firmware/components/slate_action/slate_action.c::provider disconnect reverts immediately`
  - `firmware/components/slate_action/slate_action.c::another provider disconnect does not revert action`
- **3.** An action result that arrives late, or a second time, changes nothing.
  - `firmware/components/slate_action/slate_action.c::late result is ignored`
  - `firmware/components/slate_action/slate_action.c::duplicate result is ignored`
- **4.** The state store holds one entry per provider and resource pair, however many tiles bind it.
  - `firmware/components/slate_state/slate_state.c::one pair bound twice is one entry`
- **5.** A binding set the store refuses leaves the active set as it was.
  - `firmware/components/slate_state/slate_state.c::a refused rebuild leaves the active set alone`
- **6.** The editor offers exactly the time zones the firmware can apply.
  - `editor/tests/settings.test.ts::the editor list is exactly the firmware timezone list`
- **7.** Changing the time zone in the editor changes no other setting.
  - `editor/tests/settings.test.ts::changing timezone preserves every unrelated setting`
- **8.** The `binary_sensor` phrasings and `device_class` icons that `CONFIGURATION.md` documents are exactly the ones the Home Assistant provider uses.
  - `editor/tests/ha.test.ts::the documented binary_sensor phrasings are exactly the firmware ones`
  - `editor/tests/ha.test.ts::the documented device_class icons are exactly the firmware ones`
- **9.** A system bar item bound to a resource takes at least two slots, and a scene cannot be a bar item.
  - `editor/tests/bar.test.ts::a bound bar item is refused in one slot and a scene is refused outright`
  - `editor/tests/bar.test.ts::a resource is widened to two slots without leaving the bar`
- **10.** Nothing installs itself, and the editor says so: with the daily update check on or off, its note says the panel installs nothing on its own.
  - `editor/tests/update.test.ts::both notes keep the promise that nothing installs itself`
- **11.** Every failure the update component can report has a sentence in the editor, and a code the editor does not know is shown rather than hidden.
  - `editor/tests/update.test.ts::every failure the update component can report has a sentence`
  - `editor/tests/update.test.ts::an unrecognised code is shown rather than swallowed`
- **12.** A malformed Tuya catalog is never shown as an account with no devices.
  - `editor/tests/tuya.test.ts::a malformed catalog does not masquerade as an empty account`
