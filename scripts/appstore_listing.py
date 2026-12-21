"""The listing push (app-store spec): make the Mac App Store listing in App Store Connect
match packaging/appstore/, for English (U.S.). Run it by hand on the developer's Mac,
with the same API key options as the setup checker; CI never runs it.

    uv run python scripts/appstore_listing.py --api-key-p8 AuthKey_XXXX.p8 \\
        --key-id XXXX --issuer-id <issuer UUID>            # preview: writes nothing
    uv run python scripts/appstore_listing.py ... --apply  # writes the changes

It writes only while the open App Store version is being prepared or was rejected. It
leaves What's New (CI's), other languages, App Privacy, the price, availability and
trader status alone.
"""

from __future__ import annotations

import argparse
import difflib
import getpass as getpass_module
import hashlib
import itertools
import re
import sys
import time
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import httpx
from appstore_bundle import BUNDLE_ID
from appstore_ci import EDITABLE, RELEASED, AppStoreConnect, AppStoreConnectError, shorten

KIT = Path(__file__).resolve().parent.parent / "packaging" / "appstore"
LOCALE = "en-US"

# The age-rating questions (App Store Connect API 4.6.1, ageRatingDeclarations). The
# overrides, the GRAC number and developerAgeRatingInfoUrl aren't questions: never sent.
YES_NO_QUESTIONS = (
    "advertising", "ageAssurance", "datingAndRelationships", "gambling", "healthOrWellnessTopics",
    "lootBox", "messagingAndChat", "parentalControls", "sharedLocation", "socialMedia",
    "socialMediaAgeRestricted", "unrestrictedWebAccess", "userGeneratedContent",
)
LEVEL_QUESTIONS = (
    "alcoholTobaccoOrDrugUseOrReferences", "contests", "gamblingSimulated", "gunsOrOtherWeapons",
    "horrorOrFearThemes", "matureOrSuggestiveThemes", "medicalOrTreatmentInformation",
    "profanityOrCrudeHumor", "sexualContentGraphicAndNudity", "sexualContentOrNudity",
    "violenceCartoonOrFantasy", "violenceRealistic", "violenceRealisticProlongedGraphicOrSadistic",
)
# The kit names a question by its API name in snake_case, except these.
_KIT_KEYS = {
    "alcoholTobaccoOrDrugUseOrReferences": "alcohol_tobacco_or_drug_references",
    "violenceCartoonOrFantasy": "cartoon_or_fantasy_violence",
    "violenceRealistic": "realistic_violence",
}
_NOT_SENT = ("every_other_content_question", "expected_rating")  # notes for the developer
_YES_NO = {"Yes": True, "No": False}
_LEVELS = {"None": "NONE", "Infrequent/Mild": "INFREQUENT_OR_MILD", "Frequent/Intense": "FREQUENT_OR_INTENSE",
           "Infrequent": "INFREQUENT", "Frequent": "FREQUENT"}
_LEVEL_WORDS = {value: words for words, value in _LEVELS.items()}

# App information that App Store Connect no longer lets anyone edit.
_CLOSED_INFO = frozenset({"READY_FOR_DISTRIBUTION", "REPLACED_WITH_NEW_INFO"})
_LABELS = {
    "contentRightsDeclaration": "third-party content",
    "primaryCategory": "primary category",
    "secondaryCategory": "secondary category",
    "name": "name",
    "subtitle": "subtitle",
    "privacyPolicyUrl": "privacy policy URL",
    "copyright": "copyright",
    "description": "description",
    "keywords": "keywords",
    "supportUrl": "support URL",
    "marketingUrl": "marketing URL",
}

# The App Review values that must never be in the repository: asked on every run without
# showing what is typed, sent only to App Store Connect. (key, label), in asking order;
# the first six are appStoreReviewDetails attributes, the rest fill in the notes. No
# Google account or YouTube API key: the App Store build reads YouTube with its own key.
PRIVATE = (
    ("demoAccountName", "Twitch review account user name"),
    ("demoAccountPassword", "Twitch review account password"),
    ("contactFirstName", "contact first name"),
    ("contactLastName", "contact last name"),
    ("contactPhone", "contact phone"),
    ("contactEmail", "contact email"),
    ("recording_link", "screen recording link for the review notes"),
)
_REVIEW_KEYS = 6  # PRIVATE[:6] are appStoreReviewDetails attributes
# The one table of review-notes placeholders: each notes answer and the placeholder in
# review-notes.md it takes the place of.
NOTES_PLACEHOLDERS = (("recording_link", "<screen recording link>"),)
_AS_TYPED = frozenset({"demoAccountPassword"})  # sent exactly as typed, spaces included
HIDDEN = "<hidden>"

SCREENSHOT_TYPE = "APP_DESKTOP"  # the Mac screenshot set
_SHOT_DONE = frozenset({"UPLOAD_COMPLETE", "COMPLETE"})  # uploaded; Apple processing or done
_PROCESSING_CHECKS = 60  # at most 5 minutes, 5 s apart
_CHECKS_PER_LINE = 6  # a waiting line every 30 s of processing
STILL_PROCESSING = "Apple is still processing the screenshots; App Store Connect shows them when it's done."

UP_TO_DATE = "The listing is up to date."
NOTES_WAITING = ("review notes: differ from review-notes.md; answer the screen recording link to write them")
PREVIEW = ("Fields that differ from packaging/appstore/ (nothing written; run again with "
           "--apply to write them):")
NO_OPEN_VERSION = ("No version is open in App Store Connect: a new version must exist first "
                   "(the next stable tag creates one).")


@dataclass(frozen=True)
class Kit:
    """The listing kit in App Store Connect's terms: attribute (or relationship) name →
    value, per resource."""
    app: dict
    categories: dict
    info_localization: dict
    age_rating: dict
    version: dict
    version_localization: dict
    notes: str  # review-notes.md, with its two placeholders
    screenshots: tuple[Path, ...]  # name order = upload order


def _snake(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def _category(name: str) -> str:
    """"Social Networking" → SOCIAL_NETWORKING, "Photo & Video" → PHOTO_AND_VIDEO."""
    return re.sub(r"[^A-Z]+", "_", name.upper().replace("&", "AND")).strip("_")


def _age_rating(answers: dict) -> dict:
    """Every question: the kit's answer where it names one, else No or None; Made for
    Kids off."""
    questions = {_KIT_KEYS.get(name, _snake(name)): name for name in (*YES_NO_QUESTIONS, *LEVEL_QUESTIONS)}
    rating: dict = {name: False for name in YES_NO_QUESTIONS} | {name: "NONE" for name in LEVEL_QUESTIONS}
    for key, answer in answers.items():
        if key in _NOT_SENT:
            continue
        question = questions.get(key)
        if question is None:
            raise ValueError(f"[age_rating] {key} isn't an age-rating question")
        table = _YES_NO if question in YES_NO_QUESTIONS else _LEVELS
        if answer not in table:
            raise ValueError(f"[age_rating] {key} = {answer!r}: the answer must be one of {', '.join(table)}")
        rating[question] = table[answer]
    rating["kidsAgeBand"] = None
    return rating


def load_kit(folder: Path = KIT) -> Kit:
    """packaging/appstore/ as App Store Connect values. ValueError names a value it can't
    put in the API's terms."""
    with (folder / "listing.toml").open("rb") as file:
        listing = tomllib.load(file)
    rights = listing["content_rights"]
    if rights.startswith("Yes"):
        declaration = "USES_THIRD_PARTY_CONTENT"
    elif rights.startswith("No"):
        declaration = "DOES_NOT_USE_THIRD_PARTY_CONTENT"
    else:
        raise ValueError(f"content_rights must start with Yes or No, not {rights!r}")
    notes = (folder / "review-notes.md").read_text(encoding="utf-8").strip()
    for _key, placeholder in NOTES_PLACEHOLDERS:
        if placeholder not in notes:
            raise ValueError(f"review-notes.md has no {placeholder} to fill in")
    screenshots = tuple(sorted((folder / "screenshots").glob("*.png")))
    if not screenshots:  # an empty kit would empty App Store Connect's Mac set
        raise ValueError("screenshots/ has no .png files")
    return Kit(
        app={"contentRightsDeclaration": declaration},
        categories={"primaryCategory": _category(listing["primary_category"]),
                    "secondaryCategory": _category(listing["secondary_category"])},
        info_localization={"name": listing["name"], "subtitle": listing["subtitle"],
                           "privacyPolicyUrl": listing["privacy_policy_url"]},
        age_rating=_age_rating(listing["age_rating"]),
        version={"copyright": listing["copyright"]},
        version_localization={"description": listing["description"].strip(), "keywords": listing["keywords"],
                              "supportUrl": listing["support_url"], "marketingUrl": listing["marketing_url"]},
        notes=notes,
        screenshots=screenshots,
    )


@dataclass(frozen=True)
class Resource:
    type: str  # JSON:API type, such as "appInfoLocalizations"
    id: str
    attributes: dict  # as App Store Connect returned them


@dataclass(frozen=True)
class Shot:
    """A screenshot in App Store Connect's Mac set."""
    id: str
    checksum: str | None  # the MD5 hex given when it was uploaded
    state: str | None  # assetDeliveryState.state


@dataclass(frozen=True)
class Snapshot:
    """What App Store Connect holds now for the open version's listing."""
    app: Resource
    info: Resource  # the app information open for editing
    categories: dict  # primaryCategory / secondaryCategory → appCategories id or None
    info_localization: Resource  # en-US
    age_rating: Resource
    version: Resource  # the open version
    version_localization: Resource  # en-US
    review: Resource | None = None  # App Review Information, None before it's created
    screenshot_set: str | None = None  # the Mac set's id, None before it's created
    shots: tuple[Shot, ...] = ()  # the Mac set's screenshots, in order


@dataclass(frozen=True)
class Change:
    """One field to write: `key` of `target` from `old` to `new`."""
    target: Resource
    key: str
    label: str  # what the output calls it
    old: object
    new: object
    private: bool = False  # the output never shows the values
    relationship: bool = False  # a category: sent as a relationship


class ListingConnect(AppStoreConnect):
    """The App Store Connect calls of the listing push (API 4.6.1), on top of CI's client
    (token, errors, app_id, versions)."""

    def _data(self, path: str, params: dict | None = None):
        return self._call("GET", path, params=params)["data"]

    @staticmethod
    def _resource(item: dict) -> Resource:
        return Resource(item["type"], item["id"], dict(item.get("attributes") or {}))

    def _english(self, path: str, owner: str) -> Resource:
        found = next((item for item in self._data(path) if item["attributes"].get("locale") == LOCALE), None)
        if found is None:
            raise AppStoreConnectError(None, f"{owner} has no English (U.S.) localization")
        return self._resource(found)

    def _screenshots(self, localization_id: str) -> tuple[str | None, tuple[Shot, ...]]:
        sets = self._data(f"/v1/appStoreVersionLocalizations/{localization_id}/appScreenshotSets",
                          {"filter[screenshotDisplayType]": SCREENSHOT_TYPE})
        found = next((item["id"] for item in sets
                      if item["attributes"].get("screenshotDisplayType") == SCREENSHOT_TYPE), None)
        if found is None:
            return None, ()
        return found, tuple(Shot(item["id"], item["attributes"].get("sourceFileChecksum"),
                                 (item["attributes"].get("assetDeliveryState") or {}).get("state"))
                            for item in self._data(f"/v1/appScreenshotSets/{found}/appScreenshots"))

    def snapshot(self, app_id: str, version_id: str) -> Snapshot:
        infos = self._data(f"/v1/apps/{app_id}/appInfos", {"include": "primaryCategory,secondaryCategory"})
        info = next((item for item in infos if item["attributes"].get("state") not in _CLOSED_INFO), None)
        if info is None:
            raise AppStoreConnectError(None, "the app has no app information open for editing")
        relationships = info.get("relationships") or {}
        categories = {name: ((relationships.get(name) or {}).get("data") or {}).get("id")
                      for name in ("primaryCategory", "secondaryCategory")}
        localization = self._english(f"/v1/appStoreVersions/{version_id}/appStoreVersionLocalizations",
                                     "The open version")
        screenshot_set, shots = self._screenshots(localization.id)
        return Snapshot(
            app=self._resource(self._data(f"/v1/apps/{app_id}")),
            info=self._resource(info),
            categories=categories,
            info_localization=self._english(f"/v1/appInfos/{info['id']}/appInfoLocalizations",
                                            "The app information"),
            age_rating=self._resource(self._data(f"/v1/appInfos/{info['id']}/ageRatingDeclaration")),
            version=self._resource(self._data(f"/v1/appStoreVersions/{version_id}")),
            version_localization=localization,
            review=self._review(version_id),
            screenshot_set=screenshot_set,
            shots=shots,
        )

    def _review(self, version_id: str) -> Resource | None:
        """The version's review details; App Store Connect answers 404 or null before
        they exist."""
        try:
            found = self._data(f"/v1/appStoreVersions/{version_id}/appStoreReviewDetail")
        except AppStoreConnectError as exc:
            if exc.status == 404:
                return None
            raise
        return self._resource(found) if found else None

    def replace_screenshots(self, localization_id: str, set_id: str | None, old_ids: Sequence[str],
                            files: Sequence[Path], sleep, progress=lambda line: None) -> bool:
        """Replace the Mac set with `files`, in that order: delete the old screenshots,
        reserve, upload and commit each file, set the order, then wait for Apple's
        processing. False when Apple is still processing after the wait."""
        if set_id is None:
            set_id = self._call("POST", "/v1/appScreenshotSets", body={"data": {
                "type": "appScreenshotSets", "attributes": {"screenshotDisplayType": SCREENSHOT_TYPE},
                "relationships": {"appStoreVersionLocalization": {
                    "data": {"type": "appStoreVersionLocalizations", "id": localization_id}}},
            }})["data"]["id"]
        for shot_id in old_ids:
            self._call("DELETE", f"/v1/appScreenshots/{shot_id}")
        uploaded: list[tuple[str, str]] = []
        for path in files:
            progress(f"Uploading {path.name}…")
            data = path.read_bytes()
            reserved = self._call("POST", "/v1/appScreenshots", body={"data": {
                "type": "appScreenshots", "attributes": {"fileName": path.name, "fileSize": len(data)},
                "relationships": {"appScreenshotSet": {"data": {"type": "appScreenshotSets", "id": set_id}}},
            }})["data"]
            for operation in reserved["attributes"].get("uploadOperations") or []:
                self._upload(path.name, operation, data)
            self._call("PATCH", f"/v1/appScreenshots/{reserved['id']}", body={"data": {
                "type": "appScreenshots", "id": reserved["id"],
                "attributes": {"uploaded": True, "sourceFileChecksum": _md5(data)},
            }})
            uploaded.append((reserved["id"], path.name))
        self._call("PATCH", f"/v1/appScreenshotSets/{set_id}/relationships/appScreenshots",
                   body={"data": [{"type": "appScreenshots", "id": shot_id} for shot_id, _name in uploaded]})
        return self._processed(uploaded, sleep, progress)

    def _upload(self, name: str, operation: dict, data: bytes) -> None:
        """One part of an upload, to Apple's presigned URL: its own headers only, never
        the API token."""
        offset, length = operation["offset"], operation["length"]
        headers = {header["name"]: header["value"] for header in operation.get("requestHeaders") or []}
        try:
            response = self._client.request(operation["method"], operation["url"], headers=headers,
                                            content=data[offset:offset + length])
        except httpx.HTTPError as exc:
            raise AppStoreConnectError(None, f"uploading {name}: {exc!r}") from exc
        if response.status_code >= 400:
            raise AppStoreConnectError(response.status_code, f"uploading {name}: {response.text}")

    def _processed(self, shots: list[tuple[str, str]], sleep, progress) -> bool:
        pending = dict(shots)
        for check in range(_PROCESSING_CHECKS):
            if check and check % _CHECKS_PER_LINE == 0:  # a line at least every 30 s (AVF-44)
                progress(f"Waiting for Apple to process the screenshots ({check * 5} s so far)…")
            for shot_id, name in list(pending.items()):
                state = self._data(f"/v1/appScreenshots/{shot_id}")["attributes"].get("assetDeliveryState") or {}
                if state.get("state") == "COMPLETE":
                    del pending[shot_id]
                elif state.get("state") == "FAILED":
                    errors = "; ".join(": ".join(part for part in (error.get("code"), error.get("description"))
                                                 if part)
                                       for error in state.get("errors") or [])
                    errors = "; ".join(part for part in errors.split("; ") if part)
                    if not errors:
                        raise AppStoreConnectError(None, f"Apple couldn't process {name} and gave no reason.")
                    raise AppStoreConnectError(None, f"Apple couldn't process {name}: {errors}")
            if not pending:
                return True
            if check < _PROCESSING_CHECKS - 1:
                sleep(5)
        return False

    def create_review_detail(self, version_id: str, attributes: dict) -> None:
        self._call("POST", "/v1/appStoreReviewDetails", body={"data": {
            "type": "appStoreReviewDetails", "attributes": attributes,
            "relationships": {"appStoreVersion": {"data": {"type": "appStoreVersions", "id": version_id}}},
        }})

    def write(self, target: Resource, attributes: dict, relationships: dict) -> None:
        """PATCH only the given attributes and category relationships of `target`."""
        data: dict = {"type": target.type, "id": target.id}
        if attributes:
            data["attributes"] = attributes
        if relationships:
            data["relationships"] = {name: {"data": {"type": "appCategories", "id": category}}
                                     for name, category in relationships.items()}
        self._call("PATCH", f"/v1/{target.type}/{target.id}", body={"data": data})


def _md5(data: bytes) -> str:
    return hashlib.md5(data, usedforsecurity=False).hexdigest()


def _text(value) -> str:
    return (value or "").replace("\r\n", "\n").strip()


def same(old, new) -> bool:
    """Text (or nothing) compares without line-end or surrounding-space noise, None
    counting as ""; anything else exactly, so an unanswered question differs from No."""
    if isinstance(old, str | None) and isinstance(new, str | None):
        return _text(old) == _text(new)
    return old == new


def ask_private(getpass) -> dict[str, str]:
    """One hidden prompt per private App Review value, in PRIVATE order; "" keeps App
    Store Connect's value. The password is kept exactly as typed (AVF-55); the rest
    lose surrounding spaces."""
    answers = {}
    for key, label in PRIVATE:
        typed = getpass(f"{label} (not shown; empty keeps App Store Connect's): ")
        answers[key] = typed if key in _AS_TYPED else typed.strip()
    return answers


def hide(text: str, private: dict[str, str]) -> str:
    """`text` with every given private value replaced by <hidden>."""
    for value in sorted((value for value in private.values() if value), key=len, reverse=True):
        text = text.replace(value, HIDDEN)
    return text


def _review_changes(kit: Kit, review: Resource, private: dict[str, str]) -> list[Change]:
    current = review.attributes
    labels = dict(PRIVATE)
    found = [Change(review, key, labels[key], current.get(key), private[key], private=True)
             for key, _label in PRIVATE[:_REVIEW_KEYS] if private.get(key) and not same(current.get(key), private[key])]
    if (private.get("demoAccountName") or private.get("demoAccountPassword")) \
            and current.get("demoAccountRequired") is not True:
        found.append(Change(review, "demoAccountRequired", "Sign-in required", current.get("demoAccountRequired"),
                            True))
    if _notes_answered(private):
        notes = kit.notes
        for key, placeholder in NOTES_PLACEHOLDERS:
            notes = notes.replace(placeholder, private[key])
        if not same(current.get("notes"), notes):
            found.append(Change(review, "notes", "review notes", current.get("notes"), notes, private=True))
    return found


def _notes_answered(private: dict[str, str]) -> bool:
    """Every notes answer given: only then are the notes written, so App Review never
    gets a placeholder."""
    return all(private.get(key) for key, _placeholder in NOTES_PLACEHOLDERS)


def _matches_notes(kit_notes: str, notes) -> bool:
    """Whether `notes` are the kit's notes with some one-line value where each
    placeholder is: how an earlier run's notes compare without the private answers."""
    pieces = re.split("|".join(re.escape(placeholder) for _key, placeholder in NOTES_PLACEHOLDERS),
                      kit_notes)
    return re.fullmatch("[^\n]+".join(re.escape(piece) for piece in pieces), _text(notes)) is not None


def notes_waiting(kit: Kit, snapshot: Snapshot, private: dict[str, str]) -> bool:
    """Whether App Review's notes differ from review-notes.md while this run can't write
    them: a notes answer left empty. Before App Review details exist, the
    notes are setup step 14's job, not a difference."""
    if snapshot.review is None or _notes_answered(private):
        return False
    return not _matches_notes(kit.notes, snapshot.review.attributes.get("notes"))


def _screenshot_changes(kit: Kit, snapshot: Snapshot) -> list[Change]:
    """The Mac set matches the kit when it holds the kit's files, by content, in name
    order, each uploaded; otherwise one change replaces the whole set."""
    wanted = [_md5(path.read_bytes()) for path in kit.screenshots]
    if len(wanted) == len(snapshot.shots) and all(
            shot.checksum == checksum and shot.state in _SHOT_DONE
            for shot, checksum in zip(snapshot.shots, wanted, strict=True)):
        return []
    return [Change(Resource("appScreenshotSets", snapshot.screenshot_set or "", {}), "screenshots",
                   "screenshots", tuple(shot.id for shot in snapshot.shots), kit.screenshots)]


def changes(kit: Kit, snapshot: Snapshot, private: dict[str, str] | None = None) -> list[Change]:
    """Every field that differs from the kit and the given private values, in write
    order."""
    found: list[Change] = []

    def compare(target: Resource, wanted: dict, current: dict | None = None, label=None,
                relationship: bool = False) -> None:
        current = target.attributes if current is None else current
        for key, new in wanted.items():
            if not same(current.get(key), new):
                found.append(Change(target, key, label(key) if label else _LABELS[key], current.get(key), new,
                                    relationship=relationship))

    compare(snapshot.app, kit.app)
    compare(snapshot.info, kit.categories, current=snapshot.categories, relationship=True)
    compare(snapshot.info_localization, kit.info_localization)
    compare(snapshot.age_rating, kit.age_rating, label=lambda key: f"age rating: {key}")
    compare(snapshot.version, kit.version)
    compare(snapshot.version_localization, kit.version_localization)
    found += _review_changes(kit, snapshot.review or Resource("appStoreReviewDetails", "", {}), private or {})
    found += _screenshot_changes(kit, snapshot)
    return found


def _show(value) -> str:
    if value is None or value == "":
        return "(empty)"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if value in _LEVEL_WORDS:
        return _LEVEL_WORDS[value]
    return f'"{value}"'


def describe(change: Change) -> list[str]:
    """The output lines for a change: current → new, a line diff for text with several
    lines, and only "will change" for a private value."""
    if change.private:
        return [f"{change.label}: will change"]
    if change.key == "screenshots":
        return [f"screenshots: will be replaced with {', '.join(path.name for path in change.new)}"]
    if any(isinstance(value, str) and "\n" in value for value in (change.old, change.new)):
        diff = difflib.unified_diff(_text(change.old).splitlines(), _text(change.new).splitlines(),
                                    "current", "new", n=1, lineterm="")
        return [f"{change.label}:", *diff]
    return [f"{change.label}: {_show(change.old)} → {_show(change.new)}"]


def _write(store, version_id: str, snapshot: Snapshot, group: list[Change], sleep, progress) -> bool:
    """Write one resource's changes; False when Apple is still processing screenshots."""
    target = group[0].target
    if target.type == "appScreenshotSets":
        [change] = group
        return store.replace_screenshots(snapshot.version_localization.id, target.id or None, change.old,
                                         change.new, sleep, progress)
    attributes = {change.key: change.new for change in group if not change.relationship}
    if target.type == "appStoreReviewDetails" and not target.id:
        store.create_review_detail(version_id, attributes)
    else:
        store.write(target, attributes, {change.key: change.new for change in group if change.relationship})
    return True


def run(store, kit: Kit, *, apply: bool, getpass, out, sleep) -> int:
    """Preview (or, with `apply`, write) the listing; the exit status."""
    private: dict[str, str] = {}
    try:
        app = store.app_id(BUNDLE_ID)
        if app is None:
            out(f"App Store Connect has no app with bundle ID {BUNDLE_ID}: create the app record first")
            return 1
        version = next((v for v in store.versions(app) if v.state not in RELEASED), None)
        if version is None:
            out(NO_OPEN_VERSION)
            return 1
        if version.state not in EDITABLE:
            out(f"The listing can't change while version {version.version_string} is "
                f"{version.state.lower().replace('_', ' ')}.")
            return 1
        private = ask_private(getpass)  # only once the version can take the answers
        snapshot = store.snapshot(app, version.id)
        found = changes(kit, snapshot, private)
        waiting = [NOTES_WAITING] if notes_waiting(kit, snapshot, private) else []
        if not found and not waiting:
            out(UP_TO_DATE)
            return 0
        if not apply:
            out(PREVIEW)
            for change in found:
                for line in describe(change):
                    out(line)
            for line in waiting:
                out(line)
            return 0
        # One write per resource, in the kit's order; App Store Connect's first refusal
        # ends the run, and what was written before it stays written.
        for _target, grouped in itertools.groupby(found, key=lambda change: (change.target.type, change.target.id)):
            group = list(grouped)
            processed = _write(store, version.id, snapshot, group, sleep, out)
            for change in group:
                for line in describe(change):
                    out(line)
            if not processed:
                out(STILL_PROCESSING)
        for line in waiting:
            out(line)
        if found:
            out(f"Wrote {len(found)} change{'' if len(found) == 1 else 's'}.")
        return 0
    except AppStoreConnectError as exc:
        out(shorten(hide(str(exc), private)))  # hidden first, then cut (AVF-56)
        return 1


def main(argv: list[str] | None = None, getpass=getpass_module.getpass, out=print,
         client: httpx.Client | None = None, sleep=time.sleep) -> int:
    parser = argparse.ArgumentParser(
        description="Push the Mac App Store listing in packaging/appstore/ to App Store Connect. "
                    "Without --apply it only lists what differs.")
    parser.add_argument("--api-key-p8", required=True, type=Path, help="App Store Connect API key (.p8)")
    parser.add_argument("--key-id", required=True)
    parser.add_argument("--issuer-id", required=True)
    parser.add_argument("--apply", action="store_true", help="write the changes (default: only list them)")
    parser.add_argument("--kit", type=Path, default=KIT, help="the listing kit (default packaging/appstore)")
    args = parser.parse_args(argv)
    try:
        key = args.api_key_p8.read_bytes()
    except OSError:
        out(f"can't read {args.api_key_p8}")
        return 1
    try:
        store = ListingConnect(args.key_id, args.issuer_id, key, client=client)
    except ValueError:
        out(f"{args.api_key_p8.name} isn't an App Store Connect API key")
        return 1
    try:
        kit = load_kit(args.kit)
    except ValueError as exc:
        out(f"{args.kit}: {exc}")
        return 1
    return run(store, kit, apply=args.apply, getpass=getpass, out=out, sleep=sleep)


if __name__ == "__main__":
    sys.exit(main())
