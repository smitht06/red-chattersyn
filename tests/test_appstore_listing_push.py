"""The listing push, scripts/appstore_listing.py (app-store capability): ALP-1..20.

Every test runs the real script against FakeConnect, an in-memory App Store Connect
behind httpx.MockTransport that answers in Apple's JSON:API shapes (App Store Connect
API 4.6.1). Nothing touches the network."""

from __future__ import annotations

import base64
import hashlib
import json
import shutil
import tomllib
from pathlib import Path

import appstore_listing
import httpx
import pytest
from appstore_bundle import BUNDLE_ID
from appstore_listing import load_kit
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

KIT = Path(__file__).resolve().parent.parent / "packaging" / "appstore"
API = "https://api.appstoreconnect.apple.com"
PREVIEW = ("Fields that differ from packaging/appstore/ (nothing written; run again with "
           "--apply to write them):")
UP_TO_DATE = "The listing is up to date."
NOTES_WAITING = ("review notes: differ from review-notes.md; answer the screen recording link to write them")
WRITES =("PATCH", "POST", "PUT", "DELETE")
SHOTS = ("1-chat.png", "2-dashboard.png", "3-tabs.png")

# The kit's age-rating answers in the API's terms, worked out by hand from
# packaging/appstore/listing.toml: the ten named questions, then every other question
# No or None, and Made for Kids off. The overrides are not questions: never sent.
KIT_AGE_RATING = {
    "userGeneratedContent": True,
    "messagingAndChat": True,
    "socialMedia": False,
    "unrestrictedWebAccess": False,
    "advertising": False,
    "profanityOrCrudeHumor": "INFREQUENT_OR_MILD",
    "matureOrSuggestiveThemes": "INFREQUENT_OR_MILD",
    "alcoholTobaccoOrDrugUseOrReferences": "INFREQUENT_OR_MILD",
    "violenceCartoonOrFantasy": "INFREQUENT_OR_MILD",
    "violenceRealistic": "INFREQUENT_OR_MILD",
    "ageAssurance": False,
    "datingAndRelationships": False,
    "gambling": False,
    "healthOrWellnessTopics": False,
    "lootBox": False,
    "parentalControls": False,
    "sharedLocation": False,
    "socialMediaAgeRestricted": False,
    "contests": "NONE",
    "gamblingSimulated": "NONE",
    "gunsOrOtherWeapons": "NONE",
    "horrorOrFearThemes": "NONE",
    "medicalOrTreatmentInformation": "NONE",
    "sexualContentGraphicAndNudity": "NONE",
    "sexualContentOrNudity": "NONE",
    "violenceRealisticProlongedGraphicOrSadistic": "NONE",
    "kidsAgeBand": None,
}

# Every attribute Apple documents for each resource (OpenAPI 4.6.1), so the fake answers
# with complete objects, as App Store Connect does.
AGE_RATING_ATTRIBUTES = (
    "advertising", "alcoholTobaccoOrDrugUseOrReferences", "contests", "datingAndRelationships",
    "gambling", "gamblingSimulated", "gunsOrOtherWeapons", "healthOrWellnessTopics", "kidsAgeBand",
    "lootBox", "medicalOrTreatmentInformation", "messagingAndChat", "parentalControls",
    "profanityOrCrudeHumor", "ageAssurance", "sexualContentGraphicAndNudity", "sexualContentOrNudity",
    "sharedLocation", "socialMedia", "socialMediaAgeRestricted", "horrorOrFearThemes",
    "matureOrSuggestiveThemes", "unrestrictedWebAccess", "userGeneratedContent",
    "violenceCartoonOrFantasy", "violenceRealisticProlongedGraphicOrSadistic", "violenceRealistic",
    "ageRatingOverride", "ageRatingOverrideV2", "koreaAgeRatingOverride",
    "gracRatingClassificationNumber", "developerAgeRatingInfoUrl",
)
# (parent type, path segment) → (child type, the child's relationship to the parent)
CHILDREN = {
    ("apps", "appStoreVersions"): ("appStoreVersions", "app"),
    ("apps", "appInfos"): ("appInfos", "app"),
    ("appInfos", "appInfoLocalizations"): ("appInfoLocalizations", "appInfo"),
    ("appStoreVersions", "appStoreVersionLocalizations"): ("appStoreVersionLocalizations", "appStoreVersion"),
    ("appStoreVersionLocalizations", "appScreenshotSets"): ("appScreenshotSets", "appStoreVersionLocalization"),
}
ONE_CHILD = {
    ("appInfos", "ageRatingDeclaration"): ("ageRatingDeclarations", "appInfo"),
    ("appStoreVersions", "appStoreReviewDetail"): ("appStoreReviewDetails", "appStoreVersion"),
}
REVIEW_ATTRIBUTES = ("contactFirstName", "contactLastName", "contactPhone", "contactEmail",
                     "demoAccountName", "demoAccountPassword", "demoAccountRequired", "notes")
# What each update request (PATCH) accepts, per Apple's *UpdateRequest schemas; the fake
# refuses anything else with 409, as App Store Connect does.
UPDATABLE = {
    "apps": {"accessibilityUrl", "bundleId", "primaryLocale", "subscriptionStatusUrl",
             "subscriptionStatusUrlVersion", "subscriptionStatusUrlForSandbox",
             "subscriptionStatusUrlVersionForSandbox", "contentRightsDeclaration",
             "streamlinedPurchasingEnabled", "groupPurchaseInvitationMode"},
    "appInfoLocalizations": {"name", "subtitle", "privacyPolicyUrl", "privacyChoicesUrl", "privacyPolicyText"},
    "ageRatingDeclarations": set(AGE_RATING_ATTRIBUTES),
    "appStoreVersions": {"versionString", "copyright", "reviewType", "releaseType", "earliestReleaseDate",
                         "usesIdfa", "downloadable"},
    "appStoreVersionLocalizations": {"description", "keywords", "marketingUrl", "promotionalText",
                                     "supportUrl", "whatsNew"},
    "appStoreReviewDetails": set(REVIEW_ATTRIBUTES),
    "appScreenshots": {"sourceFileChecksum", "uploaded"},
}
RELATIONSHIPS = {
    "appInfos": {"primaryCategory", "primarySubcategoryOne", "primarySubcategoryTwo", "secondaryCategory",
                 "secondarySubcategoryOne", "secondarySubcategoryTwo"},
}
CATEGORIES = ("primaryCategory", "secondaryCategory")


def _error(status: int, detail: str) -> httpx.Response:
    return httpx.Response(status, json={"errors": [{"status": str(status), "code": "ERROR",
                                                    "title": "An error occurred", "detail": detail}]})


class FakeConnect:
    """An in-memory App Store Connect for the listing push: one Mac app with an open
    version 1.0 and an empty English (U.S.) listing."""

    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.refusals: list[tuple[str, str, int, str]] = []  # (type, attribute, status, detail)
        self.missing_as_null = False  # a missing to-one answers {"data": null} instead of 404
        self.set_order: dict[str, list[str]] = {}  # screenshot set → its screenshots, in order
        self.parts: dict[str, dict[int, bytes]] = {}  # screenshot → uploaded parts by number
        self.received: dict[str, bytes] = {}  # screenshot → its bytes, joined at the commit
        self.processing_failures: dict[str, tuple[str, str]] = {}  # file name → (code, description)
        self.stay_processing = False  # committed screenshots never finish processing
        self.finish_after_gets: int | None = None  # with stay_processing: done after N reads
        self.shot_gets: dict[str, int] = {}
        self.upload_status: int | None = None  # refuse every upload part with this status
        self.refuse_text: tuple[str, int, str] | None = None  # (type, status, plain-text body)
        self.objects: dict[tuple[str, str], dict] = {}
        self.add("apps", "app1", {
            "accessibilityUrl": None, "name": "ChatterSyn", "bundleId": BUNDLE_ID, "sku": "CHATTERSYN",
            "primaryLocale": "en-US", "isOrEverWasMadeForKids": False, "contentRightsDeclaration": None,
            "streamlinedPurchasingEnabled": False})
        self.add("appStoreVersions", "v1", {
            "platform": "MAC_OS", "versionString": "1.0", "appStoreState": "PREPARE_FOR_SUBMISSION",
            "appVersionState": "PREPARE_FOR_SUBMISSION", "copyright": None, "reviewType": "APP_STORE",
            "releaseType": "MANUAL", "earliestReleaseDate": None, "downloadable": True,
            "createdDate": "2026-12-11T00:00:00-08:00"}, app="app1")
        self.add("appInfos", "info1", {"appStoreState": "PREPARE_FOR_SUBMISSION",
                                       "state": "PREPARE_FOR_SUBMISSION"},
                 app="app1", primaryCategory=None, secondaryCategory=None)
        self.add("appInfoLocalizations", "infoloc1", {
            "locale": "en-US", "name": "ChatterSyn", "subtitle": None, "privacyPolicyUrl": None,
            "privacyChoicesUrl": None, "privacyPolicyText": None}, appInfo="info1")
        self.add("ageRatingDeclarations", "age1", dict.fromkeys(AGE_RATING_ATTRIBUTES), appInfo="info1")
        self.add("appStoreVersionLocalizations", "loc1", {
            "description": None, "locale": "en-US", "keywords": None, "marketingUrl": None,
            "promotionalText": None, "supportUrl": None, "whatsNew": None}, appStoreVersion="v1")

    def add(self, type_: str, id_: str, attributes: dict, **relationships) -> None:
        self.objects[(type_, id_)] = {"attributes": attributes, "relationships": relationships}

    def attributes(self, type_: str, id_: str) -> dict:
        return self.objects[(type_, id_)]["attributes"]

    def relationships(self, type_: str, id_: str) -> dict:
        return self.objects[(type_, id_)]["relationships"]

    def add_review(self, **attributes) -> None:
        """Review details for version 1.0 (App Review Information), as `review1`."""
        self.add("appStoreReviewDetails", "review1", dict.fromkeys(REVIEW_ATTRIBUTES) | attributes,
                 appStoreVersion="v1")

    @staticmethod
    def _shot(name: str, size: int, checksum: str | None, state: str, operations=None, errors=()) -> dict:
        return {"fileSize": size, "fileName": name, "sourceFileChecksum": checksum, "imageAsset": None,
                "assetToken": None, "assetType": "SCREENSHOT", "uploadOperations": operations,
                "assetDeliveryState": {"errors": list(errors), "warnings": [], "state": state}}

    def add_screenshot_set(self, shots) -> None:
        """An APP_DESKTOP set `set1` on loc1 holding (file name, checksum, state) shots,
        as `old1`, `old2`, ..."""
        self.add("appScreenshotSets", "set1", {"screenshotDisplayType": "APP_DESKTOP"},
                 appStoreVersionLocalization="loc1")
        self.set_order["set1"] = []
        for number, (name, checksum, state) in enumerate(shots, start=1):
            self.add("appScreenshots", f"old{number}", self._shot(name, 100, checksum, state),
                     appScreenshotSet="set1")
            self.set_order["set1"].append(f"old{number}")

    def screenshots(self) -> list[dict]:
        """The APP_DESKTOP set's screenshots, in order."""
        [set_id] = [id_ for (type_, id_) in self.objects if type_ == "appScreenshotSets"]
        return [self.attributes("appScreenshots", id_) | {"id": id_} for id_ in self.set_order[set_id]]

    def writes(self) -> list[httpx.Request]:
        return [request for request in self.requests if request.method in WRITES]

    def refuse(self, type_: str, attribute: str, status: int, detail: str) -> None:
        """Refuse every write to `type_` that carries `attribute`, with Apple's error body."""
        self.refusals.append((type_, attribute, status, detail))

    def _json(self, type_: str, id_: str, include: set[str]) -> dict:
        stored = self.objects[(type_, id_)]
        relationships = {}
        for name, target in stored["relationships"].items():
            relationship = {"links": {"self": f"{API}/v1/{type_}/{id_}/relationships/{name}"}}
            if name in include:  # App Store Connect sends a relationship's data only when included
                relationship["data"] = {"type": "appCategories", "id": target} if target else None
            relationships[name] = relationship
        return {"type": type_, "id": id_, "attributes": dict(stored["attributes"]),
                "relationships": relationships, "links": {"self": f"{API}/v1/{type_}/{id_}"}}

    def _children(self, child_type: str, back: str, parent: str) -> list[str]:
        return [id_ for (type_, id_), stored in self.objects.items()
                if type_ == child_type and stored["relationships"].get(back) == parent]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        parts = request.url.path.split("/")
        if (request.method == "GET" and self.finish_after_gets is not None and len(parts) == 4
                and parts[2] == "appScreenshots" and ("appScreenshots", parts[3]) in self.objects):
            self.shot_gets[parts[3]] = self.shot_gets.get(parts[3], 0) + 1
            if self.shot_gets[parts[3]] >= self.finish_after_gets:
                self.attributes("appScreenshots", parts[3])["assetDeliveryState"]["state"] = "COMPLETE"
        if request.method == "GET":
            return self._get(request)
        if request.method == "PATCH":
            return self._patch(request)
        if request.method == "POST":
            return self._post(request)
        if request.method == "PUT" and request.url.host == "upload.example" and self.upload_status:
            return httpx.Response(self.upload_status, text="<html>upload refused</html>")
        if request.method == "PUT" and request.url.host == "upload.example":
            shot, part = request.url.path.strip("/").split("/")
            self.parts.setdefault(shot, {})[int(part)] = request.content
            return httpx.Response(200)
        if request.method == "DELETE":
            parts = request.url.path.split("/")[2:]
            if len(parts) == 2 and parts[0] == "appScreenshots" and (parts[0], parts[1]) in self.objects:
                del self.objects[(parts[0], parts[1])]
                for order in self.set_order.values():
                    if parts[1] in order:
                        order.remove(parts[1])
                return httpx.Response(204)
        return _error(405, f"{request.method} {request.url.path} is not supported here")

    @staticmethod
    def _link(data: dict, name: str) -> dict:
        return ((data.get("relationships") or {}).get(name) or {}).get("data") or {}

    def _post_screenshot_set(self, data: dict) -> httpx.Response:
        localization = self._link(data, "appStoreVersionLocalization")
        if (data.get("attributes") or {}).get("screenshotDisplayType") != "APP_DESKTOP" \
                or localization.get("type") != "appStoreVersionLocalizations" \
                or ("appStoreVersionLocalizations", localization.get("id")) not in self.objects:
            return _error(409, "an APP_DESKTOP set needs its appStoreVersionLocalization")
        id_ = f"set{len(self.objects)}"
        self.add("appScreenshotSets", id_, {"screenshotDisplayType": "APP_DESKTOP"},
                 appStoreVersionLocalization=localization["id"])
        self.set_order[id_] = []
        return httpx.Response(201, json={"data": self._json("appScreenshotSets", id_, set())})

    def _post_screenshot(self, data: dict) -> httpx.Response:
        """Reserves a screenshot: two upload parts at upload.example (Apple's own URLs are
        presigned, so they take no Authorization header)."""
        attributes = data.get("attributes") or {}
        screenshot_set = self._link(data, "appScreenshotSet")
        if screenshot_set.get("type") != "appScreenshotSets" or screenshot_set.get("id") not in self.set_order \
                or not isinstance(attributes.get("fileSize"), int) or not attributes.get("fileName"):
            return _error(409, "a screenshot needs fileName, fileSize and its appScreenshotSet")
        id_ = f"shot{len(self.objects)}"
        size, half = attributes["fileSize"], attributes["fileSize"] // 2
        operations = [{"method": "PUT", "url": f"https://upload.example/{id_}/{number}", "length": length,
                       "offset": offset, "requestHeaders": [{"name": "Content-Type", "value": "image/png"}]}
                      for number, (offset, length) in enumerate(((0, half), (half, size - half)), start=1)]
        self.add("appScreenshots", id_, self._shot(attributes["fileName"], size, None, "AWAITING_UPLOAD",
                                                   operations), appScreenshotSet=screenshot_set["id"])
        self.set_order[screenshot_set["id"]].append(id_)
        return httpx.Response(201, json={"data": self._json("appScreenshots", id_, set())})

    def _commit_screenshot(self, id_: str, attributes: dict) -> httpx.Response:
        shot = self.attributes("appScreenshots", id_)
        if attributes.get("uploaded") is True:
            self.received[id_] = b"".join(part for _number, part in sorted(self.parts.get(id_, {}).items()))
            failure = self.processing_failures.get(shot["fileName"])
            state = "FAILED" if failure else "UPLOAD_COMPLETE" if self.stay_processing else "COMPLETE"
            errors = [{"code": failure[0], "description": failure[1]}] if failure else []
            shot.update(sourceFileChecksum=attributes.get("sourceFileChecksum"), uploadOperations=None,
                        assetDeliveryState={"errors": errors, "warnings": [], "state": state})
        return httpx.Response(200, json={"data": self._json("appScreenshots", id_, set())})

    def _post(self, request: httpx.Request) -> httpx.Response:
        parts = request.url.path.split("/")[2:]
        data = json.loads(request.content)["data"]
        if parts == ["appScreenshotSets"] and data.get("type") == "appScreenshotSets":
            return self._post_screenshot_set(data)
        if parts == ["appScreenshots"] and data.get("type") == "appScreenshots":
            return self._post_screenshot(data)
        if parts != ["appStoreReviewDetails"] or data.get("type") != "appStoreReviewDetails":
            return _error(404, f"The path {request.url.path} does not match a resource here")
        attributes = data.get("attributes", {})
        if unknown := set(attributes) - set(REVIEW_ATTRIBUTES):
            return _error(409, f"appStoreReviewDetails has no {', '.join(sorted(unknown))}")
        if refused := self._refused("appStoreReviewDetails", attributes):
            return refused
        version = (((data.get("relationships") or {}).get("appStoreVersion") or {}).get("data") or {})
        if version.get("type") != "appStoreVersions" or ("appStoreVersions", version.get("id")) not in self.objects:
            return _error(409, "relationships.appStoreVersion must link the version")
        if self._children("appStoreReviewDetails", "appStoreVersion", version["id"]):
            return _error(409, "The version already has review details")
        id_ = f"review{len(self.objects)}"
        self.add("appStoreReviewDetails", id_, dict.fromkeys(REVIEW_ATTRIBUTES) | attributes,
                 appStoreVersion=version["id"])
        return httpx.Response(201, json={"data": self._json("appStoreReviewDetails", id_, set())})

    def _refused(self, type_: str, attributes: dict) -> httpx.Response | None:
        if self.refuse_text and self.refuse_text[0] == type_:
            return httpx.Response(self.refuse_text[1], text=self.refuse_text[2])  # not JSON
        for refused_type, attribute, status, detail in self.refusals:
            if refused_type == type_ and attribute in attributes:
                return _error(status, detail)
        return None

    def _patch(self, request: httpx.Request) -> httpx.Response:
        parts = request.url.path.split("/")[2:]
        if len(parts) == 4 and parts[0] == "appScreenshotSets" and parts[2:] == ["relationships", "appScreenshots"]:
            linkages = json.loads(request.content)["data"]
            ids = [linkage["id"] for linkage in linkages if linkage.get("type") == "appScreenshots"]
            if parts[1] not in self.set_order or sorted(ids) != sorted(self.set_order[parts[1]]) \
                    or len(ids) != len(linkages):
                return _error(409, "the new order must list exactly the set's screenshots")
            self.set_order[parts[1]] = ids
            return httpx.Response(204)
        if len(parts) != 2 or (parts[0], parts[1]) not in self.objects:
            return _error(404, f"The path {request.url.path} does not match a resource here")
        type_, id_ = parts
        data = json.loads(request.content)["data"]
        if data.get("type") != type_ or data.get("id") != id_:
            return _error(409, f"The body's type and id don't match {request.url.path}")
        attributes = data.get("attributes", {})
        relationships = data.get("relationships", {})
        unknown = (set(attributes) - UPDATABLE.get(type_, set())) | (set(relationships) - RELATIONSHIPS.get(type_, set()))
        if unknown:
            return _error(409, f"{type_} has no updatable {', '.join(sorted(unknown))}")
        if refused := self._refused(type_, attributes):
            return refused
        if type_ == "appScreenshots":
            return self._commit_screenshot(id_, attributes)
        for name, value in relationships.items():
            linkage = value["data"]
            if linkage is not None and linkage.get("type") != "appCategories":
                return _error(409, f"{name} must link appCategories")
        self.attributes(type_, id_).update(attributes)
        for name, value in relationships.items():
            self.relationships(type_, id_)[name] = value["data"]["id"] if value["data"] else None
        return httpx.Response(200, json={"data": self._json(type_, id_, set())})

    def _get(self, request: httpx.Request) -> httpx.Response:
        parts = request.url.path.split("/")[2:]  # after "", "v1"
        params = request.url.params
        include = set(filter(None, params.get("include", "").split(",")))
        if parts == ["apps"]:
            found = [id_ for (type_, id_), stored in self.objects.items()
                     if type_ == "apps" and stored["attributes"]["bundleId"] == params.get("filter[bundleId]")]
            return httpx.Response(200, json={"data": [self._json("apps", id_, include) for id_ in found]})
        if len(parts) == 2 and (parts[0], parts[1]) in self.objects:
            return httpx.Response(200, json={"data": self._json(parts[0], parts[1], include)})
        if len(parts) == 3:
            parent_type, parent, segment = parts
            if (parent_type, segment) == ("appScreenshotSets", "appScreenshots") and parent in self.set_order:
                found = self.set_order[parent]
                return httpx.Response(200, json={"data": [self._json("appScreenshots", id_, include) for id_ in found],
                                                 "meta": {"paging": {"total": len(found), "limit": 50}}})
            if (parent_type, segment) in CHILDREN:
                child_type, back = CHILDREN[(parent_type, segment)]
                found = self._children(child_type, back, parent)
                if child_type == "appScreenshotSets" and params.get("filter[screenshotDisplayType]"):
                    found = [id_ for id_ in found if self.attributes(child_type, id_)["screenshotDisplayType"]
                             == params["filter[screenshotDisplayType]"]]
                if child_type == "appStoreVersions" and params.get("filter[platform]"):
                    found = [id_ for id_ in found
                             if self.attributes(child_type, id_)["platform"] == params["filter[platform]"]]
                return httpx.Response(200, json={"data": [self._json(child_type, id_, include) for id_ in found],
                                                 "meta": {"paging": {"total": len(found), "limit": 50}}})
            if (parent_type, segment) in ONE_CHILD:
                child_type, back = ONE_CHILD[(parent_type, segment)]
                found = self._children(child_type, back, parent)
                if found:
                    return httpx.Response(200, json={"data": self._json(child_type, found[0], include)})
                if self.missing_as_null and (parent_type, parent) in self.objects:
                    return httpx.Response(200, json={"data": None})
        return _error(404, f"The path {request.url.path} does not match a resource here")


def _unb64(part: str) -> bytes:
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


def _listing(kit: Path) -> dict:
    with (kit / "listing.toml").open("rb") as file:
        return tomllib.load(file)


def _md5(path: Path) -> str:
    return hashlib.md5(path.read_bytes()).hexdigest()


def fill_from_kit(fake: FakeConnect, kit: Path, *, screenshots: bool = True) -> None:
    """Gives the fake the kit's listing, worked out from listing.toml by hand (not by
    load_kit), so a comparison has nothing left to change: with `screenshots`, also the
    kit's three screenshots, processed."""
    if screenshots:
        fake.add_screenshot_set([(name, _md5(kit / "screenshots" / name), "COMPLETE") for name in SHOTS])
    listing = _listing(kit)
    fake.attributes("apps", "app1")["contentRightsDeclaration"] = "USES_THIRD_PARTY_CONTENT"
    fake.relationships("appInfos", "info1").update(primaryCategory="SOCIAL_NETWORKING",
                                                   secondaryCategory="ENTERTAINMENT")
    fake.attributes("appInfoLocalizations", "infoloc1").update(
        name=listing["name"], subtitle=listing["subtitle"], privacyPolicyUrl=listing["privacy_policy_url"])
    fake.attributes("ageRatingDeclarations", "age1").update(KIT_AGE_RATING)
    fake.attributes("appStoreVersions", "v1")["copyright"] = listing["copyright"]
    fake.attributes("appStoreVersionLocalizations", "loc1").update(
        description=listing["description"].strip(), keywords=listing["keywords"],
        supportUrl=listing["support_url"], marketingUrl=listing["marketing_url"])


def _filled_notes(kit: Path, link: str = "https://youtu.be/old-recording") -> str:
    """The kit's review notes as an earlier run wrote them, with `link`."""
    return (kit / "review-notes.md").read_text(encoding="utf-8").strip().replace("<screen recording link>", link)


@pytest.fixture
def fake() -> FakeConnect:
    return FakeConnect()


@pytest.fixture
def api_key(tmp_path) -> Path:
    path = tmp_path / "AuthKey_KEY123.p8"
    key = ec.generate_private_key(ec.SECP256R1())
    path.write_bytes(key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
    return path


@pytest.fixture
def kit(tmp_path) -> Path:
    """A copy of packaging/appstore with three small, distinct screenshots."""
    folder = tmp_path / "kit"
    shutil.copytree(KIT, folder, ignore=shutil.ignore_patterns("*.png"))
    (folder / "screenshots").mkdir(exist_ok=True)
    for number, name in enumerate(SHOTS, start=1):
        (folder / "screenshots" / name).write_bytes(b"\x89PNG\r\n\x1a\n" + bytes([number]) * (300 * number))
    return folder


@pytest.fixture
def push(fake, kit, api_key):
    """Runs the listing push against the fake: push(*options, answers=()) → (exit code,
    output lines). getpass answers from `answers`, then with ""; push.prompts collects
    the prompts."""
    def run(*args: str, answers=()) -> tuple[int, list[str]]:
        lines: list[str] = []
        replies = iter(answers)

        def getpass(prompt: str) -> str:
            run.prompts.append(prompt)
            return next(replies, "")

        code = appstore_listing.main(
            ["--api-key-p8", str(api_key), "--key-id", "KEY123", "--issuer-id", "issuer-uuid",
             "--kit", str(kit), *args],
            getpass=getpass, out=lines.append, client=httpx.Client(transport=httpx.MockTransport(fake)),
            sleep=lambda seconds: None)
        return code, lines

    run.prompts = []
    return run


def test_key_options_read_the_listing(fake, push):
    """ALP-1: the key file, key ID and issuer ID given as for the setup checker sign the
    requests, and the run shows its preview."""
    code, lines = push()
    assert code == 0
    token = fake.requests[0].headers["Authorization"].removeprefix("Bearer ")
    header, payload, _signature = token.split(".")
    assert json.loads(_unb64(header))["kid"] == "KEY123"
    assert json.loads(_unb64(payload))["iss"] == "issuer-uuid"
    assert lines[0] == PREVIEW


def test_preview_lists_a_difference_and_writes_nothing(fake, kit, push):
    """ALP-3."""
    fill_from_kit(fake, kit)
    fake.attributes("appInfoLocalizations", "infoloc1")["subtitle"] = "Old subtitle"
    code, lines = push()
    assert (code, lines) == (0, [PREVIEW, 'subtitle: "Old subtitle" → "Twitch and YouTube chat in one"'])
    assert fake.writes() == []
    assert fake.attributes("appInfoLocalizations", "infoloc1")["subtitle"] == "Old subtitle"


def test_up_to_date(fake, kit, push):
    """ALP-4."""
    fill_from_kit(fake, kit)
    assert push() == (0, [UP_TO_DATE])


def test_text_compared_without_line_end_noise(fake, kit, push):
    """App Store Connect may hand the description back with Windows line ends and without
    the kit's trailing newline: still up to date."""
    fill_from_kit(fake, kit)
    raw = _listing(kit)["description"]
    assert raw.endswith("\n")
    fake.attributes("appStoreVersionLocalizations", "loc1")["description"] = raw.strip().replace("\n", "\r\n")
    assert push() == (0, [UP_TO_DATE])


def test_empty_listing_previews_every_field(fake, push):
    """ALP-3: a first preview lists every field, the description as lines."""
    code, lines = push()
    assert code == 0
    assert 'name: "ChatterSyn" → "ChatterSyn"' not in lines
    for line in ('subtitle: (empty) → "Twitch and YouTube chat in one"',
                 'third-party content: (empty) → "USES_THIRD_PARTY_CONTENT"',
                 'primary category: (empty) → "SOCIAL_NETWORKING"',
                 'secondary category: (empty) → "ENTERTAINMENT"',
                 'copyright: (empty) → "2026 RedCyberDragon"',
                 "age rating: profanityOrCrudeHumor: (empty) → Infrequent/Mild",
                 "age rating: userGeneratedContent: (empty) → Yes",
                 "age rating: gambling: (empty) → No",
                 "age rating: contests: (empty) → None",
                 "description:",
                 "+ONE FEED, ONE INPUT"):
        assert line in lines, line
    assert not any(line.startswith("age rating: kidsAgeBand") for line in lines)
    assert not any("ageRatingOverride" in line for line in lines)


@pytest.mark.parametrize("apply", [False, True])
@pytest.mark.parametrize(("state", "words"), [
    ("WAITING_FOR_REVIEW", "waiting for review"),
    ("IN_REVIEW", "in review"),
    ("PENDING_DEVELOPER_RELEASE", "pending developer release"),
    ("NEW_APPLE_STATE", "new apple state"),
])
def test_version_with_app_review_stops(fake, push, state, words, apply):
    """ALP-13."""
    fake.attributes("appStoreVersions", "v1")["appVersionState"] = state
    code, lines = push(*(["--apply"] if apply else []))
    assert (code, lines) == (1, [f"The listing can't change while version 1.0 is {words}."])
    assert fake.writes() == []
    assert push.prompts == []  # nothing is asked when nothing can be written


@pytest.mark.parametrize("apply", [False, True])
def test_no_open_version_stops(fake, push, apply):
    """ALP-14."""
    fake.attributes("appStoreVersions", "v1")["appVersionState"] = "READY_FOR_DISTRIBUTION"
    code, lines = push(*(["--apply"] if apply else []))
    assert (code, lines) == (1, ["No version is open in App Store Connect: a new version must exist "
                                 "first (the next stable tag creates one)."])
    assert fake.writes() == []
    assert push.prompts == []


def test_no_app_record(fake, push):
    """ALP-1: without the app record there is nothing to push to."""
    fake.attributes("apps", "app1")["bundleId"] = "com.example.other"
    assert push() == (1, [f"App Store Connect has no app with bundle ID {BUNDLE_ID}: create the app "
                          "record first"])


def test_kit_values(kit):
    """ALP-5's values: the kit's readable answers in the API's terms."""
    loaded = load_kit(kit)
    assert loaded.app == {"contentRightsDeclaration": "USES_THIRD_PARTY_CONTENT"}
    assert loaded.categories == {"primaryCategory": "SOCIAL_NETWORKING", "secondaryCategory": "ENTERTAINMENT"}
    assert loaded.info_localization == {"name": "ChatterSyn", "subtitle": "Twitch and YouTube chat in one",
                                        "privacyPolicyUrl": "https://chattersyn.redcyberdragon.net/privacy"}
    assert loaded.version == {"copyright": "2026 RedCyberDragon"}
    assert loaded.age_rating == KIT_AGE_RATING
    raw = _listing(kit)["description"]
    assert loaded.version_localization["description"] == raw.strip() != raw
    assert loaded.version_localization["keywords"].startswith("live,stream,")
    assert loaded.version_localization["supportUrl"] == "https://chattersyn.redcyberdragon.net"
    assert loaded.notes.startswith("ChatterSyn is a chat client") and loaded.notes.endswith("Ignore and Report.")
    assert loaded.screenshots == tuple(kit / "screenshots" / name for name in SHOTS)


@pytest.mark.parametrize(("line", "replacement", "named"), [
    ('social_media = "No"', 'social_media = "Maybe"', "social_media"),
    ('profanity_or_crude_humor = "Infrequent/Mild"', 'profanity_or_crude_humor = "Yes"',
     "profanity_or_crude_humor"),
    ('advertising = "No"', 'advertisements = "No"', "advertisements"),
])
def test_kit_answer_it_cannot_map(kit, line, replacement, named):
    """An answer or question the script can't put in the API's terms stops it, naming it."""
    listing = kit / "listing.toml"
    text = listing.read_text(encoding="utf-8")
    assert line in text
    listing.write_text(text.replace(line, replacement), encoding="utf-8")
    with pytest.raises(ValueError, match=named):
        load_kit(kit)


def test_notes_need_the_placeholder(kit):
    """The notes get the recording link where they say: without the place, stop."""
    notes = kit / "review-notes.md"
    notes.write_text(notes.read_text(encoding="utf-8").replace("<screen recording link>", ""), encoding="utf-8")
    with pytest.raises(ValueError, match="<screen recording link>"):
        load_kit(kit)


def test_kit_without_screenshots_stops(fake, kit, push):
    """A kit with no PNG screenshots (a re-shoot saved as JPEG, say) stops before App
    Store Connect is asked anything, instead of emptying the Mac set."""
    fill_from_kit(fake, kit)
    for path in (kit / "screenshots").glob("*.png"):
        path.rename(path.with_suffix(".jpg"))
    assert push("--apply") == (1, [f"{kit}: screenshots/ has no .png files"])
    assert fake.requests == []


# The first push from the empty fake: third-party content 1, categories 2, subtitle and
# privacy policy URL 2 (the name is already "ChatterSyn"), age rating 26 (kidsAgeBand is
# already off), copyright 1, description, keywords, support and marketing URL 4, and the
# screenshots 1.
FIRST_PUSH = 37
LISTING_TARGETS = {"/v1/apps/app1", "/v1/appInfos/info1", "/v1/appInfoLocalizations/infoloc1",
                   "/v1/ageRatingDeclarations/age1", "/v1/appStoreVersions/v1",
                   "/v1/appStoreVersionLocalizations/loc1"}


def _body(request: httpx.Request) -> dict:
    return json.loads(request.content)["data"]


def test_first_push_fills_the_listing(fake, kit, push):
    """ALP-5."""
    code, lines = push("--apply")
    assert (code, lines[-1]) == (0, f"Wrote {FIRST_PUSH} changes.")
    listing = _listing(kit)
    assert fake.attributes("apps", "app1")["contentRightsDeclaration"] == "USES_THIRD_PARTY_CONTENT"
    assert fake.relationships("appInfos", "info1") == {
        "app": "app1", "primaryCategory": "SOCIAL_NETWORKING", "secondaryCategory": "ENTERTAINMENT"}
    info = fake.attributes("appInfoLocalizations", "infoloc1")
    assert (info["name"], info["subtitle"], info["privacyPolicyUrl"]) == (
        "ChatterSyn", "Twitch and YouTube chat in one", "https://chattersyn.redcyberdragon.net/privacy")
    age = fake.attributes("ageRatingDeclarations", "age1")
    assert {key: age[key] for key in KIT_AGE_RATING} == KIT_AGE_RATING
    assert age["ageRatingOverrideV2"] is None and age["koreaAgeRatingOverride"] is None
    assert fake.attributes("appStoreVersions", "v1")["copyright"] == "2026 RedCyberDragon"
    version = fake.attributes("appStoreVersionLocalizations", "loc1")
    assert version["description"] == listing["description"].strip()
    assert (version["keywords"], version["supportUrl"], version["marketingUrl"]) == (
        listing["keywords"], "https://chattersyn.redcyberdragon.net", "https://chattersyn.redcyberdragon.net")
    # one write per resource, each carrying only what changed, then the screenshots
    assert [request.url.path for request in fake.writes()][:6] == [
        "/v1/apps/app1", "/v1/appInfos/info1", "/v1/appInfoLocalizations/infoloc1",
        "/v1/ageRatingDeclarations/age1", "/v1/appStoreVersions/v1", "/v1/appStoreVersionLocalizations/loc1"]
    assert _body(fake.writes()[1]) == {"type": "appInfos", "id": "info1", "relationships": {
        "primaryCategory": {"data": {"type": "appCategories", "id": "SOCIAL_NETWORKING"}},
        "secondaryCategory": {"data": {"type": "appCategories", "id": "ENTERTAINMENT"}}}}
    assert _body(fake.writes()[2])["attributes"] == {
        "subtitle": "Twitch and YouTube chat in one",
        "privacyPolicyUrl": "https://chattersyn.redcyberdragon.net/privacy"}
    assert 'subtitle: (empty) → "Twitch and YouTube chat in one"' in lines
    assert push() == (0, [UP_TO_DATE])


def test_rest_left_alone(fake, push):
    """ALP-6: What's New, other languages and everything outside the kit stay as they are."""
    fake.attributes("appStoreVersionLocalizations", "loc1")["whatsNew"] = "Old notes"
    fake.add("appStoreVersionLocalizations", "loc-fr", {
        "description": "Bonjour", "locale": "fr-FR", "keywords": None, "marketingUrl": None,
        "promotionalText": None, "supportUrl": None, "whatsNew": None}, appStoreVersion="v1")
    fake.attributes("ageRatingDeclarations", "age1")["ageRatingOverrideV2"] = "NONE"
    code, lines = push("--apply")
    assert (code, lines[-1]) == (0, f"Wrote {FIRST_PUSH} changes.")
    assert fake.attributes("appStoreVersionLocalizations", "loc1")["whatsNew"] == "Old notes"
    assert fake.attributes("appStoreVersionLocalizations", "loc-fr")["description"] == "Bonjour"
    assert fake.attributes("ageRatingDeclarations", "age1")["ageRatingOverrideV2"] == "NONE"
    for request in fake.writes():
        assert (request.url.path in LISTING_TARGETS or request.url.path.startswith("/v1/appScreenshot")
                or request.url.host == "upload.example"), request.url
    assert all("whatsNew" not in _body(request).get("attributes", {})
               for request in fake.writes() if request.url.path in LISTING_TARGETS)


def test_refusal_stops(fake, push):
    """ALP-18."""
    fake.refuse("appInfoLocalizations", "subtitle", 409, "The subtitle is too long.")
    code, lines = push("--apply")
    assert code == 1
    assert "The subtitle is too long." in lines[-1]
    assert not any(line.startswith("Wrote ") for line in lines)
    assert [request.url.path for request in fake.writes()] == [
        "/v1/apps/app1", "/v1/appInfos/info1", "/v1/appInfoLocalizations/infoloc1"]
    fake.refusals.clear()
    code, lines = push()
    assert code == 0
    for line in ('subtitle: (empty) → "Twitch and YouTube chat in one"',
                 'privacy policy URL: (empty) → "https://chattersyn.redcyberdragon.net/privacy"',
                 "age rating: profanityOrCrudeHumor: (empty) → Infrequent/Mild",
                 'copyright: (empty) → "2026 RedCyberDragon"',
                 "description:",
                 'marketing URL: (empty) → "https://chattersyn.redcyberdragon.net"'):
        assert line in lines, line
    assert not any(line.startswith(("third-party content", "primary category", "secondary category"))
                   for line in lines)


PROMPT_LABELS = ("Twitch review account user name", "Twitch review account password", "contact first name",
                 "contact last name", "contact phone", "contact email",
                 "screen recording link for the review notes")
# Answers in prompt order: Twitch user name and password, first name, last name, phone,
# email, screen-recording link.
ALL_ANSWERS = ("chattersyn_review", "s3cret-pass", "Avery", "Quinn", "+1 555 0199", "dev@example.com",
               "https://youtu.be/review-recording")
# The review-notes answer alone (the other six left empty).
NOTES_ANSWERS = ("", "", "", "", "", "", *ALL_ANSWERS[6:])


def test_answers_are_hidden(fake, kit, push):
    """ALP-7."""
    fill_from_kit(fake, kit)
    fake.add_review(demoAccountName="chattersyn_review", demoAccountPassword="old", demoAccountRequired=True,
                    notes=_filled_notes(kit))
    code, lines = push(answers=("", "s3cret-pass"))
    assert push.prompts == [f"{label} (not shown; empty keeps App Store Connect's): " for label in PROMPT_LABELS]
    assert (code, lines) == (0, [PREVIEW, "Twitch review account password: will change"])
    code, lines = push("--apply", answers=("", "s3cret-pass"))
    assert (code, lines) == (0, ["Twitch review account password: will change", "Wrote 1 change."])
    assert fake.attributes("appStoreReviewDetails", "review1")["demoAccountPassword"] == "s3cret-pass"


def test_empty_keeps_current(fake, kit, push):
    """ALP-8: an empty answer is never sent, so App Store Connect keeps its value."""
    fill_from_kit(fake, kit)
    fake.add_review(contactPhone="+1 555 0100", contactEmail="old@example.com", notes=_filled_notes(kit))
    code, lines = push("--apply", answers=("", "", "", "", "", "dev@example.com"))
    assert (code, lines) == (0, ["contact email: will change", "Wrote 1 change."])
    review = fake.attributes("appStoreReviewDetails", "review1")
    assert (review["contactPhone"], review["contactEmail"]) == ("+1 555 0100", "dev@example.com")
    assert all("contactPhone" not in _body(request).get("attributes", {}) for request in fake.writes())


def _created_review(fake) -> dict:
    """The one review-details POST, checked to link version 1.0; its attributes."""
    [request] = fake.writes()
    assert (request.method, request.url.path) == ("POST", "/v1/appStoreReviewDetails")
    body = _body(request)
    assert body["relationships"] == {"appStoreVersion": {"data": {"type": "appStoreVersions", "id": "v1"}}}
    return body["attributes"]


def test_sign_in_required(fake, kit, push):
    """ALP-20: no review details yet (HTTP 404): the account creates them, Sign-in
    required on."""
    fill_from_kit(fake, kit)
    code, lines = push("--apply", answers=("chattersyn_review", "pw-123"))
    assert (code, lines) == (0, ["Twitch review account user name: will change",
                                 "Twitch review account password: will change",
                                 "Sign-in required: (empty) → Yes", "Wrote 3 changes."])
    assert _created_review(fake) == {"demoAccountName": "chattersyn_review", "demoAccountPassword": "pw-123",
                                     "demoAccountRequired": True}


def test_missing_review_detail_as_null(fake, kit, push):
    """No review details answered as {"data": null} means the same: create them."""
    fill_from_kit(fake, kit)
    fake.missing_as_null = True
    code, _lines = push("--apply", answers=("chattersyn_review", "pw-123"))
    assert code == 0
    assert _created_review(fake)["demoAccountRequired"] is True


def test_private_values_go_nowhere_else(fake, kit, push, tmp_path, monkeypatch):
    """ALP-9."""
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    before = {path: path.read_bytes() for path in kit.rglob("*") if path.is_file()}
    code, lines = push("--apply", answers=ALL_ANSWERS)
    assert code == 0
    review = next(stored["attributes"] for (type_, _id), stored in fake.objects.items()
                  if type_ == "appStoreReviewDetails")
    assert [review[key] for key in REVIEW_ATTRIBUTES[:6]] == [
        "Avery", "Quinn", "+1 555 0199", "dev@example.com", "chattersyn_review", "s3cret-pass"]
    for value in ALL_ANSWERS[6:]:
        assert value in review["notes"], value
    output = "\n".join(lines)
    for value in ALL_ANSWERS:
        assert value not in output, value
        for request in fake.requests:
            if value.encode() in request.content or value in str(request.url):
                assert request.url.path.startswith("/v1/appStoreReviewDetails"), (value, request.url.path)
    assert list(work.iterdir()) == []
    assert {path: path.read_bytes() for path in kit.rglob("*") if path.is_file()} == before


def test_refusal_message_hides_values(fake, kit, push):
    """ALP-10."""
    fill_from_kit(fake, kit)
    fake.add_review()
    fake.refuse("appStoreReviewDetails", "contactEmail", 409, "contactEmail 'dev@example.com' is not valid")
    code, lines = push("--apply", answers=("", "", "", "", "", "dev@example.com"))
    assert code == 1
    assert lines[-1].endswith("contactEmail '<hidden>' is not valid")
    assert not any("dev@example.com" in line for line in lines)


def test_notes_filled_in(fake, kit, push):
    """ALP-11: with the link, it takes its placeholder's place."""
    fill_from_kit(fake, kit)
    fake.add_review(notes="Old notes")
    code, lines = push(answers=NOTES_ANSWERS)
    assert (code, lines) == (0, [PREVIEW, "review notes: will change"])
    code, _lines = push("--apply", answers=NOTES_ANSWERS)
    assert code == 0
    written = fake.attributes("appStoreReviewDetails", "review1")["notes"]
    kit_notes = (kit / "review-notes.md").read_text(encoding="utf-8").strip()
    assert written == kit_notes.replace("<screen recording link>", "https://youtu.be/review-recording")
    assert "SCREEN RECORDING\nhttps://youtu.be/review-recording\nIt shows" in written
    assert "<" not in written  # no placeholder reaches App Review


def test_notes_kept_without_the_link(fake, kit, push):
    """ALP-12: the link is left empty: the notes are kept."""
    fill_from_kit(fake, kit)
    fake.add_review(notes="Old notes")
    answers = ("", "", "", "", "", "dev@example.com", "")
    assert push("--apply", answers=answers) == (0, ["contact email: will change", NOTES_WAITING,
                                                    "Wrote 1 change."])
    assert fake.attributes("appStoreReviewDetails", "review1")["notes"] == "Old notes"
    [request] = fake.writes()
    assert _body(request)["attributes"] == {"contactEmail": "dev@example.com"}


@pytest.mark.parametrize("answers", [
    (),
    ("", "", "", "", "", "", ""),
], ids=["no answers", "empty link"])
def test_changed_notes_need_the_link(fake, kit, push, answers):
    """ALP-21: review-notes.md changed since App Store Connect got the notes: without the
    link the run can't write them, and says so instead of up to date."""
    fill_from_kit(fake, kit)
    fake.add_review(notes=_filled_notes(kit))
    notes = kit / "review-notes.md"
    notes.write_text(notes.read_text(encoding="utf-8") + "\nOne more thing for App Review.\n", encoding="utf-8")
    assert push(answers=answers) == (0, [PREVIEW, NOTES_WAITING])
    assert push("--apply", answers=answers) == (0, [NOTES_WAITING])
    assert fake.writes() == []


def test_notes_compared_without_the_answers(fake, kit, push):
    """Without the answers, App Store Connect's notes still match the kit's whatever an
    earlier run put where the placeholders are, Windows line ends too; a line more
    doesn't."""
    fill_from_kit(fake, kit)
    fake.add_review(notes=_filled_notes(kit).replace("\n", "\r\n"))
    assert push() == (0, [UP_TO_DATE])
    fake.attributes("appStoreReviewDetails", "review1")["notes"] = _filled_notes(kit) + "\nAdded by hand."
    assert push() == (0, [PREVIEW, NOTES_WAITING])


REPLACED = "screenshots: will be replaced with 1-chat.png, 2-dashboard.png, 3-tabs.png"
UPLOADING = [f"Uploading {name}…" for name in SHOTS]  # one line per file as it uploads


def _screenshot_reads(fake) -> list[str]:
    return [request.url.path for request in fake.requests
            if request.method == "GET" and request.url.path.startswith("/v1/appScreenshotSets/")]


def test_unchanged_screenshots(fake, kit, push):
    """ALP-15."""
    fill_from_kit(fake, kit)
    assert push("--apply") == (0, [UP_TO_DATE])
    assert _screenshot_reads(fake) == ["/v1/appScreenshotSets/set1/appScreenshots"]
    assert fake.writes() == []


def test_changed_screenshot_replaces_the_set(fake, kit, push):
    """ALP-16."""
    fill_from_kit(fake, kit)
    fake.attributes("appScreenshots", "old2")["sourceFileChecksum"] = "0" * 32
    assert push() == (0, [PREVIEW, REPLACED])
    assert push("--apply") == (0, [*UPLOADING, REPLACED, "Wrote 1 change."])
    assert ("appScreenshots", "old1") not in fake.objects and ("appScreenshots", "old2") not in fake.objects
    shots = fake.screenshots()
    assert [shot["fileName"] for shot in shots] == list(SHOTS)
    for shot, name in zip(shots, SHOTS, strict=True):
        data = (kit / "screenshots" / name).read_bytes()
        assert fake.received[shot["id"]] == data
        assert shot["sourceFileChecksum"] == hashlib.md5(data).hexdigest()
        assert shot["fileSize"] == len(data)
    uploads = [request for request in fake.requests if request.url.host == "upload.example"]
    assert len(uploads) == 6  # two parts per file
    assert all("authorization" not in request.headers for request in uploads)
    assert all(request.headers["content-type"] == "image/png" for request in uploads)
    assert push() == (0, [UP_TO_DATE])


def test_interrupted_replacement(fake, kit, push):
    """ALP-17: a run stopped mid-replacement left one finished shot and one never
    uploaded; the next run replaces the set again."""
    fill_from_kit(fake, kit, screenshots=False)
    fake.add_screenshot_set([("1-chat.png", _md5(kit / "screenshots" / "1-chat.png"), "COMPLETE"),
                             ("2-dashboard.png", None, "AWAITING_UPLOAD")])
    assert push() == (0, [PREVIEW, REPLACED])
    assert push("--apply") == (0, [*UPLOADING, REPLACED, "Wrote 1 change."])
    assert [shot["fileName"] for shot in fake.screenshots()] == list(SHOTS)
    assert all(shot["assetDeliveryState"]["state"] == "COMPLETE" for shot in fake.screenshots())


def test_no_set_creates_one(fake, kit, push):
    """ALP-16: without a Mac screenshot set, the push makes one for the English (U.S.)
    version localization."""
    fill_from_kit(fake, kit, screenshots=False)
    assert push("--apply") == (0, [*UPLOADING, REPLACED, "Wrote 1 change."])
    created = next(request for request in fake.writes() if request.url.path == "/v1/appScreenshotSets")
    assert _body(created) == {"type": "appScreenshotSets", "attributes": {"screenshotDisplayType": "APP_DESKTOP"},
                              "relationships": {"appStoreVersionLocalization": {
                                  "data": {"type": "appStoreVersionLocalizations", "id": "loc1"}}}}
    assert [shot["fileName"] for shot in fake.screenshots()] == list(SHOTS)


def test_processing_failure_stops(fake, kit, push):
    """A screenshot Apple fails to process is a refusal (ALP-18): the file and Apple's
    error, and a non-zero exit."""
    fill_from_kit(fake, kit, screenshots=False)
    fake.processing_failures["2-dashboard.png"] = ("IMAGE_INCORRECT_DIMENSIONS", "The screenshot is 100×100.")
    code, lines = push("--apply")
    assert code == 1
    assert "2-dashboard.png" in lines[-1] and "IMAGE_INCORRECT_DIMENSIONS" in lines[-1]


def test_still_processing_is_reported(fake, kit, push):
    """Apple still processing after the wait: written, and said so."""
    fill_from_kit(fake, kit, screenshots=False)
    fake.stay_processing = True
    code, lines = push("--apply")
    waiting = [f"Waiting for Apple to process the screenshots ({seconds} s so far)…"
               for seconds in range(30, 300, 30)]
    assert (code, lines) == (0, [*UPLOADING, *waiting, REPLACED,
                                 "Apple is still processing the screenshots; App Store Connect "
                                 "shows them when it's done.", "Wrote 1 change."])


def test_reordered_screenshots_are_replaced(fake, kit, push):
    """ALP-16: the same files in another order differ too (the kit's name order is the
    upload order)."""
    fill_from_kit(fake, kit, screenshots=False)
    fake.add_screenshot_set([(name, _md5(kit / "screenshots" / name), "COMPLETE")
                             for name in ("3-tabs.png", "1-chat.png", "2-dashboard.png")])
    assert push() == (0, [PREVIEW, REPLACED])


# -- app-store-view-only-and-fixes 7.4 ---------------------------------------------------


def _push_timed(fake, kit, api_key, *args, answers=()):
    """push() with a clock: (exit code, events), events being ("out", line) and
    ("sleep", seconds) in the order they happened."""
    events: list[tuple[str, object]] = []
    replies = iter(answers)
    code = appstore_listing.main(
        ["--api-key-p8", str(api_key), "--key-id", "KEY123", "--issuer-id", "issuer-uuid",
         "--kit", str(kit), *args],
        getpass=lambda prompt: next(replies, ""), out=lambda line: events.append(("out", line)),
        client=httpx.Client(transport=httpx.MockTransport(fake)),
        sleep=lambda seconds: events.append(("sleep", seconds)))
    return code, events


def test_waiting_line_every_30s_AVF_44(fake, kit, api_key):
    """AVF-44: Apple takes 2 minutes: a waiting line at least every 30 seconds."""
    fill_from_kit(fake, kit, screenshots=False)
    fake.stay_processing = True
    fake.finish_after_gets = 25  # 24 checks 5 s apart: 2 minutes
    code, events = _push_timed(fake, kit, api_key, "--apply")
    assert code == 0
    waited = 0
    for kind, value in events:
        if kind == "sleep":
            waited += value
            assert waited <= 30, events
        elif "Waiting for Apple" in value or value.startswith("Uploading "):
            waited = 0
    lines = [value for kind, value in events if kind == "out"]
    assert sum("Waiting for Apple" in line for line in lines) >= 3
    assert lines[-2:] == [REPLACED, "Wrote 1 change."]


def test_failed_without_reason_AVF_45(fake, kit, push):
    fill_from_kit(fake, kit, screenshots=False)
    fake.processing_failures["1-chat.png"] = ("", "")
    code, lines = push("--apply")
    assert code == 1
    assert lines[-1].endswith("Apple couldn't process 1-chat.png and gave no reason.")


def test_no_google_questions_AVF_54(fake, kit, push):
    """AVF-54 / GSI-9: no Google review account or key is asked for."""
    fill_from_kit(fake, kit)
    push()
    asked = " ".join(push.prompts).lower()
    assert "google" not in asked and "api key" not in asked
    assert push.prompts == [f"{label} (not shown; empty keeps App Store Connect's): "
                            for label in PROMPT_LABELS]


def test_password_as_typed_AVF_55(fake, kit, push):
    fill_from_kit(fake, kit)
    fake.add_review(demoAccountName="chattersyn_review", demoAccountPassword="old",
                    demoAccountRequired=True, notes=_filled_notes(kit))
    code, _lines = push("--apply", answers=("", "pass word "))
    assert code == 0
    assert fake.attributes("appStoreReviewDetails", "review1")["demoAccountPassword"] == "pass word "


def test_hidden_before_shortening_AVF_56(fake, kit, push):
    """AVF-56: a long non-JSON answer repeating the email across its 300th character."""
    fill_from_kit(fake, kit)
    fake.add_review()
    email = "dev@example.com"
    body = "x" * 292 + email + " and more " * 40
    fake.refuse_text = ("appStoreReviewDetails", 500, body)
    code, lines = push("--apply", answers=("", "", "", "", "", email))
    assert code == 1
    for piece in ("dev@", "@example", "example.com", "dev@exa"):
        assert not any(piece in line for line in lines), piece
    assert "<hidden>" in lines[-1]


def test_upload_refused_with_http_error(fake, kit, push):
    fill_from_kit(fake, kit, screenshots=False)
    fake.upload_status = 500
    code, lines = push("--apply")
    assert code == 1
    assert "500" in lines[-1] and "1-chat.png" in lines[-1]


def test_failed_screenshot_found_at_preview(fake, kit, push):
    fill_from_kit(fake, kit, screenshots=False)
    fake.add_screenshot_set([(name, _md5(kit / "screenshots" / name), "FAILED") for name in SHOTS])
    assert push() == (0, [PREVIEW, REPLACED])
