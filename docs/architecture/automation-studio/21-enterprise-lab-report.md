# Automation Studio enterprise lab: proven and not proven

Generated 2026-11-15 by `scripts/studio_lab_report.py` from `tests/test_automation_studio_lab.py` (real Chromium, local pages, no Oracle pod). **34 of 34 lab checks passed.**

A line says PROVEN only when its test passed in the run that wrote this file. These are imitations of Fusion-style patterns, not Oracle Fusion itself.

## Closed shadow roots

| Result | What is shown |
|---|---|
| PROVEN | the host component is reachable; parts inside are not found, and the failure points at a closed root |

## Dialogs

| Result | What is shown |
|---|---|
| PROVEN | an alert (OK is its only answer) is accepted and shown in the step's evidence |
| PROVEN | a confirm is accepted when the test says so, and its text is kept as evidence |
| PROVEN | a confirm is cancelled when the test says so |
| PROVEN | an answer that was armed but whose dialog never appeared fails the step |
| PROVEN | a prompt is answered with the text from the step |
| PROVEN | a confirm nobody planned for is cancelled and FAILS the step, never passes silently |
| PROVEN | when the dialog's text is not what the test expects, it is cancelled and the step fails |

## Downloads

| Result | What is shown |
|---|---|
| PROVEN | a clicked export is saved and recorded by name, size and SHA-256 |
| PROVEN | a download the test did not ask for is cancelled and noted, not silently saved |
| PROVEN | a file with the wrong name, or over the size limit, fails the step and is not kept |

## Drag and drop

| Result | What is shown |
|---|---|
| PROVEN | an HTML5 draggable card and a pointer-driven knob both reach their targets |
| PROVEN | a drop target that is not there fails with that reason |

## Dynamic UI

| Result | What is shown |
|---|---|
| PROVEN | a button with a random id and class that appears after a delay is found by its role and name |
| PROVEN | a loading overlay that goes away is waited out; the click then lands |

## Failure evidence

| Result | What is shown |
|---|---|
| PROVEN | a disabled button and a hidden one are reported differently from one that is missing |
| PROVEN | a click blocked by an overlay says another element is covering the target |
| PROVEN | a step recorded on another page says the page is not the one it was recorded on |

## Frames

| Result | What is shown |
|---|---|
| PROVEN | a frame that is not on the page is reported as the frame, not as a missing button |
| PROVEN | a frame inside a frame is reached by naming both |
| PROVEN | a recording made before frame identities (position 0, 1) still runs unchanged |
| PROVEN | a frame the page removes and builds again is found again after it appears |
| PROVEN | sibling iframes with an identical 'Continue' button are told apart by name, title and address |
| PROVEN | when the page swaps its frames, a named frame is still the right one (a position is not) |
| PROVEN | two frames with the same name fail with a clear message instead of picking one |

## Right-click

| Result | What is shown |
|---|---|
| PROVEN | a context menu opens on right-click and its item can be chosen |

## Scrolling

| Result | What is shown |
|---|---|
| PROVEN | scroll by an amount moves the list; scroll-to-element brings an element into view |

## Shadow DOM

| Result | What is shown |
|---|---|
| PROVEN | a locator anchored to the host component's test id clicks the right one of two identical buttons |
| PROVEN | two components with the same 'Save' button are reported as ambiguous, not guessed |
| PROVEN | an element inside two nested open shadow roots is found and clicked |

## Sign-in

| Result | What is shown |
|---|---|
| PROVEN | an API call answered 401 triggers a new sign-in call, and the original call then succeeds |
| PROVEN | an identity-provider popup opens, signs in, closes itself, and the main page shows the result |

## Uploads and lists

| Result | What is shown |
|---|---|
| PROVEN | several files attach at once, and a multi-select takes several options |

## Virtual grid

| Result | What is shown |
|---|---|
| PROVEN | a row that does not exist until the list is scrolled can be reached by scrolling the list |

## Not proven (stated on purpose)

| Area | Why |
|---|---|
| Closed shadow roots | Cannot be reached from outside, by design of the browser. QAVA clicks the host component and says so; it cannot click or read parts inside. |
| Real Oracle Fusion / OIC pages | Nothing here ran against a real pod. The pages imitate the patterns (frames, shadow DOM, overlays, virtual grids); they are not Fusion. |
| Real MFA / one-time codes | Not automated, on purpose. A test can wait for a person or use a stored session. |
| Canvas, rich-text editors, clipboard | Out of scope: no stable element to point at. |
| Visual comparison / OCR | Not built: QAVA clicks elements, never pixel coordinates. |
| Cross-origin frames recorded by the extension | A frame from another site is recorded by position only, because the browser hides its name from the parent page. |
