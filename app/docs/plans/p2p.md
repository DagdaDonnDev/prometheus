<!--
The owner's design for sister-device messaging (P2P), written down 2026-12-04 so it isn't lost.
Kept in the owner's own words. Nothing here is built yet: core/features.P2P_ENABLED = False.
Hardware notes from the same day (not part of the design): a LoRa module (SX1262, licence-free ISM
band, ~0.05 W listening) is the likely radio for deck-to-deck messages.
-->

# Prometheus P2P — Design Summary

Status: designed, not built. `P2P_ENABLED = False`. No hardware yet.

## 1. Identity

* Each device has a public unique ID, bound to hardware. The ID is a fingerprint of the device's long-term public key, not a user-chosen label.
* Hardware replacement = new device. No migration path. A re-imaged or replaced device is a stranger until paired from scratch. This is deliberate: it closes the "attacker steals a device and claims continuity" path.
* Devices pin each other's IDs on first pairing and check them on every connection. A mismatch means the device is treated as unknown until re-paired.
* Flags are local, not broadcast — each device forms its own opinion from its own pins. Broadcasting a flag would let one compromised device poison the network's view of another.
* Flags are visible to the user, not silent. A silent key change is not a key change the user can trust.

## 2. Pairing (the ceremony)

* Pairing is a physical, deliberate ceremony, one device at a time. It is not a background process.
* The dual handshake — sender adds encryption, receiver adds their own, sender decrypts their layer, receiver decrypts theirs — happens once at pairing, not per message. This is the amortization that makes the protocol viable on radio.
* The handshake produces a shared pairing secret. Both devices hold it; neither ever transmits it after pairing.
* Pairing is device-to-device, not through a central network — so it works when there's no network to be down.
* Re-pairing is the same ceremony as first pairing. One code path, one behavior to reason about.

## 3. Messaging (after pairing)

* Each message is one encrypted transmission. No per-message handshake.
* Messages are encrypted with a session key derived from the pairing secret + the date.
* Keys rotate daily. Both devices derive the new key locally; no transmission needed. Calendar-day rotation (00:00 to 00:00), not rolling-24h, because it's stateless — the date is derivable from the clock.
* Each message carries the date it was encrypted for, so a device with a wrong clock can still decrypt it and is told its clock is off. Clock drift is a visible state, not a silent failure.
* Multi-device: a device can be paired with several sister devices, each with its own session key. Pairing happens one at a time; messaging can be in any order.

## 4. Message persistence

* Ephemeral by default. A key change deletes past messages — ciphertext, plaintext cache, notification history, everything. Deletion is end-to-end, not just the ciphertext.
* Saved messages are opt-in, local-only, and device-scoped. Saving a message keeps a copy on this device only. The peer is not told, and the message is not re-sent.
* Saved messages are protected by a storage key derived locally from the pairing secret; the storage key never leaves the device.
* Saved messages are as secure as the device, not as secure as the transport. The plaintext exists briefly in memory when saved, as it does when read.
* Saved messages die with the hardware unless explicitly exported. This is the consequence of hardware-bound identity, extended to the local archive.

## 5. Recovery and the master key

* The archive is recoverable by a user-chosen set of devices (the "agreeing set"), size 1 to N. The set is chosen at setup; the protocol is the same at any size.
* `t=1` (one recovery device) is valid for a solo user. `t=10+` is valid for a community. The user picks the size knowingly; the README should describe the mechanism and the choice, not pick a threshold.
* The master key is scoped to the agreeing set. A device outside the set cannot decrypt, even if paired. This closes the "attacker joins the network and auto-decrypts" hole.
* Decryption is a deliberate act, initiated by the user on the recovery device. The recovery device holds the key but does not auto-decrypt.
* Revocation: a new recovery device can be chosen at any time, invalidating the old one. Choosing a new one is the same ceremony as choosing the first; the ceremony is the propagation. Revocation is bounded by reach — the user can only revoke what they can tell. That's the honest property, not a global one.
* Replenishment (v2, for `t>1`): the existing set agrees to add a new device to replace a lost one, restoring the threshold. Requires the set to be reachable — the scenario where the design is weakest.
* Recovery passphrase (v1, for the simpler path): the archive is exported encrypted under a user-chosen passphrase, imported on a new device after re-pairing. The passphrase is never stored on any device; losing it loses the archive.

## 6. Hardwire transfer

* Hardwire is a different trust path from radio. Physical connection bounds the attacker to the cable; it's point-to-point; the act of plugging in is the consent.
* The hardwire path is for deliberate transfers — a single message or a whole archive — between devices the user has physically connected.
* Export is explicit. The user chooses to export; the system does not auto-share. The exported copy is the user taking responsibility for it.
* Transfer to a paired device creates a new encrypted copy under the receiving device's own storage key; the original is unaffected and the receiving device is not told about the original.
* Transfer to an unpaired device (v2) requires a one-time key exchange over the wire — a pairing ceremony in miniature. This is the case that needs the most design, because a one-time ceremony done in a hurry is where security properties quietly break.

## 7. Revocation and re-keying

* New pairing request to an existing device discards the old key. A device can never hold two keys for the same peer. The new pairing replaces the old one.
* This is the revocation path: a compromised device is re-paired from scratch, and the old key is useless immediately.
* Re-pairing requires the same physical ceremony as first pairing, so an attacker in radio range cannot force a re-pair. The DoS is bounded by physical presence at both devices.
* The user is told when a device is re-paired. A silent key change is not trusted.

## 8. Failure modes and what makes them loud

* Pairing interrupted → fails cleanly, "connection failed — retry?" The state machine is confined to the pairing UI.
* Clock drift → the message carries its date; the receiver decrypts and is told its clock is off.
* GPU/capability probe can't answer → visible status line, falls back after two slow replies, remembers the fallback.
* Key change → visible to the user, with "if you didn't do this, your device may be compromised."
* Revocation not reached a device → the device is out of date until it re-syncs; the honest property is "bounded by reach," not global.

## 9. The privacy contract (README sentence, required before shipping)

"When sister-device messaging is on, messages you send to a paired device leave your device, encrypted end-to-end. Nothing else does. Pairing requires physical confirmation on both devices. Saved messages stay on the device that saved them. A device's identity is its hardware; a replaced device is a new device and must be paired from scratch."

This sentence is the contract. It has to be in the README before the feature ships, not after, because it's the sentence that keeps "No data leaving your device" true when P2P is on.
