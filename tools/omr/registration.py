"""Perspective registration for answer-sheet scans.

Four fiducials define page geometry. The QR position is an asymmetric
orientation anchor; its payload is never decoded, returned or logged.
"""
from __future__ import annotations
from dataclasses import dataclass
from itertools import combinations
import cv2
import numpy as np

@dataclass(frozen=True)
class RegistrationResult:
    aligned: np.ndarray
    homography: np.ndarray
    source_size: tuple[int, int]
    output_size: tuple[int, int]
    qr_anchor_error_px: float
    marker_candidates: int

def _center(roi, width, height):
    x, y, w, h = (float(v) for v in roi)
    if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > 1 or y + h > 1:
        raise ValueError("Invalid normalized ROI")
    return ((x + w / 2) * width, (y + h / 2) * height)

def _order_quad(points):
    points = np.asarray(points, dtype=np.float32).reshape(4, 2)
    center = points.mean(axis=0)
    angles = np.arctan2(points[:, 1] - center[1], points[:, 0] - center[0])
    return points[np.argsort(angles)]

def _marker_candidates(gray, expected_area, expected_aspect):
    blurred = cv2.GaussianBlur(gray, (5, 5), 0)
    _, binary = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    contours, _ = cv2.findContours(binary, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    found = []
    for contour in contours:
        area = float(cv2.contourArea(contour))
        if area < max(25.0, expected_area * 0.30) or area > expected_area * 3.5:
            continue
        perimeter = cv2.arcLength(contour, True)
        if perimeter <= 0:
            continue
        polygon = cv2.approxPolyDP(contour, 0.035 * perimeter, True)
        if len(polygon) != 4 or not cv2.isContourConvex(polygon):
            continue
        x, y, w, h = cv2.boundingRect(polygon)
        if min(w, h) < 6:
            continue
        aspect = w / float(h)
        if not 0.55 * expected_aspect <= aspect <= 1.8 * expected_aspect:
            continue
        if area / float(w * h) < 0.68:
            continue
        score = abs(np.log(max(area, 1.0) / expected_area)) + abs(np.log(aspect / expected_aspect))
        moments = cv2.moments(polygon)
        if moments["m00"] == 0:
            continue
        point = np.array([moments["m10"] / moments["m00"],
                          moments["m01"] / moments["m00"]], dtype=np.float32)
        found.append((point, float(score)))
    found.sort(key=lambda item: item[1])
    return found[:12]

def register_scan(image, layout, *, dpi=300, qr_detector=None,
                  max_qr_error_fraction=0.45):
    """Align a scan to template dimensions; fail closed on ambiguous orientation."""
    if image is None or not isinstance(image, np.ndarray) or image.size == 0:
        raise ValueError("Input image is empty")
    if dpi < 100 or dpi > 1200:
        raise ValueError("DPI must be between 100 and 1200")
    gray = image if image.ndim == 2 else cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    if gray.ndim != 2 or min(gray.shape) < 100:
        raise ValueError("Image is too small for page registration")
    if float(np.std(gray)) < 8.0:
        raise ValueError("Image contrast is too low for reliable registration")
    page = layout.get("page", {})
    try:
        page_w_mm, page_h_mm = float(page["width_mm"]), float(page["height_mm"])
        markers = layout["fiducials"]
        qr_roi = layout["identity"]["qr_roi"]
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("Layout requires page dimensions, fiducials and identity.qr_roi") from exc
    if page_w_mm <= 0 or page_h_mm <= 0 or len(markers) != 4:
        raise ValueError("Registration requires positive page dimensions and exactly four fiducials")
    out_w = int(round(page_w_mm / 25.4 * dpi))
    out_h = int(round(page_h_mm / 25.4 * dpi))
    if min(out_w, out_h) < 300:
        raise ValueError("Template output dimensions are too small")
    src_h, src_w = gray.shape[:2]
    target = np.array([_center(m["roi"], out_w, out_h) for m in markers], dtype=np.float32)
    marker_rois = [m["roi"] for m in markers]
    expected_area = float(np.median([r[2] * r[3] for r in marker_rois])) * src_w * src_h
    expected_aspect = float(np.median([r[2] / r[3] for r in marker_rois]))
    candidates = _marker_candidates(gray, expected_area, expected_aspect)
    if len(candidates) < 4:
        raise ValueError("Fewer than four reliable fiducial candidates were found")
    detector = qr_detector or cv2.QRCodeDetector()
    detected, qr_points = detector.detect(gray)
    if not detected or qr_points is None:
        raise ValueError("QR position could not be detected; orientation is not safe to infer")
    qr_points = np.asarray(qr_points, dtype=np.float32).reshape(-1, 2)
    if qr_points.shape != (4, 2):
        raise ValueError("QR detector returned invalid corner geometry")
    qr_center = qr_points.mean(axis=0)
    target_ordered = _order_quad(target)
    qr_expected = np.array(_center(qr_roi, out_w, out_h), dtype=np.float32)
    qx, qy, qw, qh = [float(v) for v in qr_roi]
    rx, ry, rw, rh = qx * out_w, qy * out_h, qw * out_w, qh * out_h
    best = None
    for chosen in combinations(candidates, 4):
        observed = _order_quad(np.array([item[0] for item in chosen], dtype=np.float32))
        for reverse in (False, True):
            ordered = observed[::-1] if reverse else observed
            for shift in range(4):
                src = np.roll(ordered, shift, axis=0).astype(np.float32)
                matrix = cv2.getPerspectiveTransform(src, target_ordered)
                if not np.isfinite(matrix).all() or abs(np.linalg.det(matrix)) < 1e-12:
                    continue
                mapped_qr = cv2.perspectiveTransform(qr_center.reshape(1, 1, 2), matrix)[0, 0]
                error = float(np.linalg.norm(mapped_qr - qr_expected))
                mx, my = max(2, rw * max_qr_error_fraction), max(2, rh * max_qr_error_fraction)
                if not (rx - mx <= mapped_qr[0] <= rx + rw + mx and
                        ry - my <= mapped_qr[1] <= ry + rh + my):
                    continue
                if best is None or error < best[0]:
                    best = (error, matrix)
    if best is None:
        raise ValueError("Fiducials and QR anchor do not match this template orientation")
    error, matrix = best
    if error > max(out_w, out_h) * 0.025:
        raise ValueError("Registration anchors are inconsistent; manual review required")
    aligned = cv2.warpPerspective(gray, matrix, (out_w, out_h),
                                  flags=cv2.INTER_CUBIC,
                                  borderMode=cv2.BORDER_CONSTANT, borderValue=255)
    if float(np.std(aligned)) < 8.0:
        raise ValueError("Aligned image has insufficient contrast")
    return RegistrationResult(aligned, matrix, (src_w, src_h), (out_w, out_h),
                              error, len(candidates))
