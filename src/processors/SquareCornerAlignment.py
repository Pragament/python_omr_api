from itertools import product

import cv2
import numpy as np

from src.processors.FeatureBasedAlignment import FeatureBasedAlignment
from src.utils.image import ImageUtils


class SquareCornerAlignment(FeatureBasedAlignment):
    """Align the Pragathi form to its reference using the four printed squares."""

    # The two upper squares are below the form header. Coordinates are fractions
    # of the whole sheet, in top-left, top-right, bottom-right, bottom-left order.
    CORNERS = np.float32([(0.053, 0.088), (0.947, 0.088), (0.947, 0.960), (0.053, 0.960)])
    uses_original_size = True

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        reference = cv2.imread(str(self.ref_path), cv2.IMREAD_GRAYSCALE)
        self.reference_size = reference.shape[::-1]
        self.reference_corners = self.find_corners(reference)
        if self.reference_corners is None:
            raise ValueError('Could not locate four square markers in the alignment reference')

    @classmethod
    def find_corners(cls, image):
        height, width = image.shape
        mask = cv2.threshold(image, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)[1]
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        candidates = []
        for contour in contours:
            x, y, w, h = cv2.boundingRect(contour)
            if (0.004 <= w / width <= 0.014 and 0.0035 <= h / height <= 0.011
                    and 0.65 <= (w / width) / (h / height) <= 2.4
                    and cv2.contourArea(contour) >= 0.55 * w * h):
                moments = cv2.moments(contour)
                center = (moments['m10'] / moments['m00'], moments['m01'] / moments['m00'])
                candidates.append((center, w * h))

        quadrants = []
        for cx, cy in cls.CORNERS:
            nearby = [
                ((x / width, y / height), area)
                for (x, y), area in candidates
                if abs(x / width - cx) <= 0.07 and abs(y / height - cy) <= 0.08
            ]
            if not nearby:
                return None
            nearby.sort(key=lambda item: (item[0][0] - cx) ** 2 + (item[0][1] - cy) ** 2)
            quadrants.append(nearby[:6])

        best = None
        best_score = float('inf')
        for group in product(*quadrants):
            points, areas = zip(*group)
            if max(areas) > 2.5 * min(areas):
                continue
            corners = np.float32(points)
            # Nearby text can look square. The two diagonals of the printed
            # rectangle should have roughly the same midpoint after scanning.
            diagonal_offset = corners[0] + corners[2] - corners[1] - corners[3]
            score = np.square(corners - cls.CORNERS).sum() + 6 * np.square(diagonal_offset).sum()
            if score < best_score:
                best = corners
                best_score = score
        if best is None:
            return None
        return best * np.float32([width, height])

    def apply_filter(self, image, file_path):
        corners = self.find_corners(image)
        if corners is not None:
            matrix = cv2.getPerspectiveTransform(corners, self.reference_corners)
            return cv2.warpPerspective(image, matrix, self.reference_size, borderValue=255)
        fallback_input = ImageUtils.resize_util(image, *self.ref_img.shape[::-1])
        return super().apply_filter(fallback_input, file_path)
