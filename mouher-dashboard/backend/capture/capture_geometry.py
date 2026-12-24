"""Bounded-memory foreground-only local geometric verification.

Thresholds are initial heuristics, not measured surface coverage or camera pose.
"""

import cv2
import numpy as np
import json


def features(image, mask):
    gray = cv2.imdecode(np.frombuffer(image, np.uint8), cv2.IMREAD_REDUCED_GRAYSCALE_2)
    m = cv2.imdecode(np.frombuffer(mask, np.uint8), cv2.IMREAD_GRAYSCALE)
    if gray is None or m is None:
        raise ValueError("Unreadable image or mask")
    h, w = gray.shape
    scale = min(1, 800 / max(h, w))
    gray = cv2.resize(gray, (round(w * scale), round(h * scale)))
    m = cv2.resize(m, (gray.shape[1], gray.shape[0]), interpolation=cv2.INTER_NEAREST)
    m = cv2.erode((m >= 128).astype(np.uint8) * 255, np.ones((7, 7), np.uint8))
    kp, desc = cv2.ORB_create(nfeatures=1600, fastThreshold=12).detectAndCompute(
        gray, m
    )
    pts = np.array([k.pt for k in kp], dtype=np.float32).reshape(-1, 2)
    if desc is None:
        desc = np.empty((0, 32), np.uint8)
    return pts, desc, np.array(gray.shape), float(np.count_nonzero(m))


def pair(a, b):
    p, d, shape, area = a
    q, e, other_shape, other_area = b
    report = dict(
        matches=0,
        inliers=0,
        inlier_ratio=0.0,
        overlap_proxy=0.0,
        spatial_support=0.0,
        motion_px=None,
        passed=False,
    )
    if len(d) < 2 or len(e) < 2:
        return report, set()
    matcher = cv2.BFMatcher(cv2.NORM_HAMMING)

    def ratio(x, y):
        return {
            u.queryIdx: u.trainIdx
            for row in matcher.knnMatch(x, y, k=2)
            if len(row) == 2
            for u, v in [row]
            if u.distance < 0.78 * v.distance
        }

    forward = ratio(d, e)
    back = ratio(e, d)
    pairs = [(i, j) for i, j in forward.items() if back.get(j) == i]
    report["matches"] = len(pairs)
    if len(pairs) < 12:
        return report, set()
    x = np.float32([p[i] for i, j in pairs])
    y = np.float32([q[j] for i, j in pairs])
    F, keep = cv2.findFundamentalMat(x, y, cv2.FM_RANSAC, 1.5, 0.995)
    if F is None or F.shape != (3, 3) or keep is None:
        return report, set()
    good = keep.ravel().astype(bool)
    ids = {v for v, k in zip(pairs, good) if k}
    n = len(ids)
    if n < 3:
        return report, ids
    support = min(
        cv2.contourArea(cv2.convexHull(x[good])) / max(area, 1),
        cv2.contourArea(cv2.convexHull(y[good])) / max(other_area, 1),
    )
    motion = float(
        np.median(
            np.linalg.norm(x[good] / shape[::-1] - y[good] / other_shape[::-1], axis=1)
        )
        * 800
    )
    report.update(
        inliers=n,
        inlier_ratio=n / len(pairs),
        overlap_proxy=n / max(1, min(len(d), len(e))),
        spatial_support=float(support),
        motion_px=motion,
    )
    report["passed"] = bool(
        n >= 16 and report["inlier_ratio"] >= 0.45 and support >= 0.035
    )
    return report, ids


def prior_steps(root, step):
    order = {"middle": 0, "upper": 1, "lower": 2}

    def key(s):
        h, _, i = s.split("_")
        return order[h], int(i)

    current = key(step)
    rows = []
    from dataset_storage import records

    for row in records(root):
        if row.get("kind") != "photo":
            continue
        if (
            row.get("state") in ("accepted", "review_pending")
            and key(row["step"]) < current
        ):
            rows.append(row)
    return sorted(rows, key=lambda r: key(r["step"]))[-2:]


def head_mask(mask, semantic):
    if not semantic:
        return mask
    m = cv2.imdecode(np.frombuffer(mask, np.uint8), cv2.IMREAD_GRAYSCALE)
    s = cv2.imdecode(np.frombuffer(semantic, np.uint8), cv2.IMREAD_GRAYSCALE)
    if m is None or s is None or m.shape != s.shape:
        raise ValueError("Invalid head semantic mask")
    return cv2.imencode(
        ".png", ((m >= 128) & np.isin(s, [1, 3, 5])).astype(np.uint8) * 255
    )[1].tobytes()


def evaluate(root, step, image, mask, semantic=None):
    # Dense video sampling is for annotation; not evidence of 3D geometry.
    raw = root / "video" / "frames" / (step + ".jpg")
    if (root / "video" / "manifest.json").is_file() and raw.is_file():
        return dict(version=1, stage="video_annotation", references=[], passed=False,
                    duplicate_suspected=False, three_view_tracks=None,
                    guidance="Video frame: geometry not verified; manual annotation approval required.")
    current = features(image, head_mask(mask, semantic))
    rows = prior_steps(root, step)
    report = dict(
        version=1,
        feature_count=len(current[0]),
        references=[],
        three_view_tracks=None,
        passed=False,
        stage="bootstrap" if len(rows) < 2 else "three_view",
    )
    if len(current[0]) < 24:
        report["guidance"] = (
            "Too few foreground features. Improve light, focus or subject texture."
        )
        return report
    if not rows:
        if step != "middle_photo_000":
            report["guidance"] = "Capture the first reference view before continuing."
            return report
        report.update(
            passed=True, guidance="First reference accepted; geometry not yet verified."
        )
        return report
    previous = []
    links = []
    for row in rows:
        sem = row.get("maskLayers", {}).get("semantic")
        use_head = row.get("quality", {}).get("capture_target") == "head" and sem
        f = features(
            (root / row["file"]).read_bytes(),
            head_mask(
                (root / row["mask"]).read_bytes(),
                (root / sem).read_bytes() if use_head else None,
            ),
        )
        result, ids = pair(f, current)
        result["step"] = row["step"]
        report["references"].append(result)
        previous.append(f)
        links.append(ids)
    last = report["references"][-1]
    duplicate = last["motion_px"] is not None and last["motion_px"] < 1.5
    report["duplicate_suspected"] = bool(duplicate)
    if len(rows) == 2:
        _, old_link = pair(previous[0], previous[1])
        a_to_b = dict(old_link)
        b_to_c = dict(links[1])
        tracks = sum(
            1 for a, c in links[0] if a in a_to_b and b_to_c.get(a_to_b[a]) == c
        )
        report["three_view_tracks"] = tracks
    report["passed"] = bool(
        last["passed"]
        and not duplicate
        and (
            len(rows) < 2
            or (report["references"][0]["passed"] and report["three_view_tracks"] >= 6)
        )
    )
    report["guidance"] = (
        "Local geometry verified; actual surface coverage and pose remain unverified."
        if report["passed"]
        else (
            "Move slightly farther from the previous viewpoint."
            if duplicate
            else "Retake with more shared visible texture and a smaller viewpoint change."
        )
    )
    return report
