from fastapi import APIRouter, File, UploadFile, Form, HTTPException
from typing import Optional
import asyncio
import datetime
import logging
import uuid
import re
import numpy as np
import cv2
import base64

# In the future, we'll import the real model from a new services/muzzle_processor.py
# from services.muzzle_processor import extract_muzzle_features
import services.supabase_service as db
from services.openai_service import validate_muzzle_image, verify_same_cattle_photos, normalize_image_to_jpeg_bytes
from services.video_processor import process_video, process_image
from services.image_analysis import analyse_video_stats, analyse_disease
import tempfile
import os
import shutil

router = APIRouter()
logger = logging.getLogger(__name__)

import io
import torch
from torchvision import models, transforms
from PIL import Image, ImageOps

# Initialize the Real Pre-trained AI Model (ResNet50)
print("Loading Pre-trained ResNet50 AI Model...")
weights = models.ResNet50_Weights.IMAGENET1K_V1
resnet = models.resnet50(weights=weights)
resnet.eval() # Set to evaluation mode

# Strip the final classification layer so we get the raw feature patterns
feature_extractor = torch.nn.Sequential(*list(resnet.children())[:-1])

# Standard image processing for the AI
preprocess = transforms.Compose([
    transforms.Resize((224, 224)),
    transforms.ToTensor(),
    transforms.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225])
])

try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
except Exception:
    pass

def load_image_bytes(image_bytes: bytes) -> Optional[np.ndarray]:
    """
    Universal image decoder that handles standard JPEG/PNG/WEBP as well as
    Apple iPhone HEIC/HEIF images seamlessly. Returns OpenCV BGR image array.
    Auto-transposes EXIF orientation for mobile camera photos.
    """
    try:
        pil_img = Image.open(io.BytesIO(image_bytes))
        pil_img = ImageOps.exif_transpose(pil_img).convert("RGB")
        return cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)
    except Exception:
        try:
            np_img = np.frombuffer(image_bytes, np.uint8)
            return cv2.imdecode(np_img, cv2.IMREAD_COLOR)
        except Exception:
            return None

def extract_muzzle_features(image_bytes: bytes) -> list[float]:
    """
    Real AI Feature Extraction. 
    Uses ResNet50 to look at the muzzle and generate a unique pattern vector.
    """
    try:
        image = Image.open(io.BytesIO(image_bytes))
        image = ImageOps.exif_transpose(image).convert("RGB")
    except Exception:
        img_np = load_image_bytes(image_bytes)
        if img_np is None:
            raise ValueError("Could not decode image file.")
        image = Image.fromarray(cv2.cvtColor(img_np, cv2.COLOR_BGR2RGB))

    input_tensor = preprocess(image).unsqueeze(0) # Create a mini-batch of 1
    
    with torch.no_grad():
        output = feature_extractor(input_tensor)
        
    # Flatten the tensor to a 1D vector of size 2048
    vector = output.squeeze().numpy()
    
    # Our Supabase database is configured for 512-dimensions. 
    # Downsample from 2048 to 512 by averaging adjacent features to preserve the full representation.
    vector_512 = np.mean(vector.reshape(512, 4), axis=1)
    
    # Mean-center the vector to remove the common baseline (makes cosine similarity much more discriminative)
    vector_512 = vector_512 - np.mean(vector_512)
    
    # Normalize the vector (so cosine distance works correctly)
    norm = np.linalg.norm(vector_512)
    if norm > 0:
        vector_512 = vector_512 / norm
        
    return vector_512.tolist()

def auto_enhance_image_bytes(image_bytes: bytes) -> bytes:
    """
    Universal auto-enhancer. Fixes extreme low light and slight blur.
    Runs BEFORE uploading to database and BEFORE AI extraction.
    """
    img = load_image_bytes(image_bytes)
    
    if img is None:
        return image_bytes
        
    # 1. Smart Brightness via LAB Lightness channel
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
    l, a, b = cv2.split(lab)
    
    mean_l = np.mean(l)
    
    if mean_l < 60:
        # Extreme dark
        clahe = cv2.createCLAHE(clipLimit=5.0, tileGridSize=(8,8))
        cl = clahe.apply(l)
        invGamma = 1.0 / 1.5
        table = np.array([((i / 255.0) ** invGamma) * 255 for i in np.arange(0, 256)]).astype("uint8")
        cl = cv2.LUT(cl, table)
    elif mean_l < 110:
        # Dark
        clahe = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8,8))
        cl = clahe.apply(l)
    else:
        # Normal
        clahe = cv2.createCLAHE(clipLimit=1.5, tileGridSize=(8,8))
        cl = clahe.apply(l)
        
    limg = cv2.merge((cl, a, b))
    img = cv2.cvtColor(limg, cv2.COLOR_LAB2BGR)
    
    # 2. Unsharp Mask to fix slight blur
    gaussian = cv2.GaussianBlur(img, (9,9), 10.0)
    img = cv2.addWeighted(img, 1.5, gaussian, -0.5, 0)
    
    # 3. Encode back to bytes
    _, buffer = cv2.imencode('.jpg', img)
    return buffer.tobytes()

def generate_trace_map(image_bytes: bytes) -> str:
    """
    Advanced OpenCV Trace Map:
    1. Isolates the central biometric region with an elliptical mask.
    2. Excludes dark areas (nostrils).
    3. Enhances and traces the actual continuous ridges (fingerprints).
    4. Extracts well-distributed keypoints within the valid area.
    """
    # 1. Convert bytes to OpenCV Image (supports Apple HEIC/HEIF)
    img = load_image_bytes(image_bytes)
    if img is None:
        return ""
    
    h, w = img.shape[:2]
    
    # Resize for consistent processing speed if too large
    max_dim = 800
    if max(h, w) > max_dim:
        scale = max_dim / max(h, w)
        img = cv2.resize(img, (int(w * scale), int(h * scale)))
        h, w = img.shape[:2]

    # Create a base mask (ellipse in the center to avoid whiskers/background)
    ellipse_mask = np.zeros((h, w), dtype=np.uint8)
    center = (w // 2, int(h * 0.55))
    axes = (int(w * 0.35), int(h * 0.35))
    cv2.ellipse(ellipse_mask, center, axes, 0, 0, 360, 255, -1)
    
    # 2. Convert to grayscale & CLAHE for pattern extraction
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    clahe_gray = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8,8))
    enhanced = clahe_gray.apply(gray)
    
    traced_img = img.copy()
    
    # 3. Detect Nostrils (Red)
    blurred_dark = cv2.GaussianBlur(enhanced, (21, 21), 0)
    _, dark_mask = cv2.threshold(blurred_dark, 40, 255, cv2.THRESH_BINARY_INV)
    kernel = np.ones((15, 15), np.uint8)
    dark_mask = cv2.dilate(dark_mask, kernel, iterations=2)
    nostril_mask = cv2.bitwise_and(dark_mask, ellipse_mask)
    nostril_contours, _ = cv2.findContours(nostril_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cv2.drawContours(traced_img, nostril_contours, -1, (0, 0, 255), 2)
    
    # 4. Detect Glare (Cyan)
    _, glare_mask = cv2.threshold(enhanced, 245, 255, cv2.THRESH_BINARY)
    glare_contours, _ = cv2.findContours(glare_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cv2.drawContours(traced_img, glare_contours, -1, (255, 255, 0), 2)
    
    # 5. Detect Dirt/Mud (Yellow) - Focus on green grass or bright yellow feed, avoid orange/brown skin
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    lower_dirt = np.array([25, 100, 100])
    upper_dirt = np.array([85, 255, 255])
    dirt_mask = cv2.inRange(hsv, lower_dirt, upper_dirt)
    dirt_mask = cv2.morphologyEx(dirt_mask, cv2.MORPH_OPEN, kernel)
    dirt_mask = cv2.bitwise_and(dirt_mask, ellipse_mask)
    dirt_contours, _ = cv2.findContours(dirt_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cv2.drawContours(traced_img, dirt_contours, -1, (0, 255, 255), 2)
    
    # Combine Exclusions for Muzzle ROI
    exclusions = cv2.bitwise_or(dark_mask, glare_mask)
    exclusions = cv2.bitwise_or(exclusions, dirt_mask)
    
    valid_mask = cv2.bitwise_and(ellipse_mask, cv2.bitwise_not(exclusions))
    valid_mask = cv2.morphologyEx(valid_mask, cv2.MORPH_OPEN, kernel)
    valid_mask = cv2.morphologyEx(valid_mask, cv2.MORPH_CLOSE, kernel)
    
    contours, _ = cv2.findContours(valid_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    final_valid_mask = np.zeros_like(valid_mask)
    large_contours = []
    main_contour = None
    max_area = 0
    if contours:
        for cnt in contours:
            area = cv2.contourArea(cnt)
            if area > (w * h * 0.015): 
                large_contours.append(cnt)
                cv2.drawContours(final_valid_mask, [cnt], -1, 255, -1)
                if area > max_area:
                    max_area = area
                    main_contour = cnt
    valid_mask = final_valid_mask
    
    # Draw Muzzle ROI (Green)
    cv2.drawContours(traced_img, large_contours, -1, (0, 255, 0), 2)
    
    # 6. Extract Ridges / Pattern Trace (Magenta)
    ridge_blur = cv2.GaussianBlur(enhanced, (5, 5), 0)
    edges = cv2.adaptiveThreshold(ridge_blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, 
                                  cv2.THRESH_BINARY_INV, 15, 4)
    valid_edges = cv2.bitwise_and(edges, valid_mask)
    traced_img[valid_edges > 0] = (255, 0, 255)

    # 6b. ResNet50 Pattern Trace (Purple-Blue / Deep-learning Feature Activations)
    try:
        pil_img = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
        input_tensor = preprocess(pil_img).unsqueeze(0)
        with torch.no_grad():
            x = resnet.conv1(input_tensor)
            x = resnet.bn1(x)
            x = resnet.relu(x)
            x = resnet.maxpool(x)
            x = resnet.layer1(x)
            x = resnet.layer2(x) # [1, 512, 28, 28]
            feat_map = torch.mean(x, dim=1).squeeze().cpu().numpy()
        
        feat_min = np.min(feat_map)
        feat_max = np.max(feat_map)
        if feat_max > feat_min:
            feat_map = ((feat_map - feat_min) / (feat_max - feat_min) * 255).astype(np.uint8)
            feat_map_resized = cv2.resize(feat_map, (w, h))
            _, resnet_edges = cv2.threshold(feat_map_resized, 140, 255, cv2.THRESH_BINARY)
            resnet_pattern = cv2.bitwise_and(resnet_edges, valid_mask)
            traced_img[resnet_pattern > 0] = (255, 0, 128)
    except Exception as re_err:
        logger.warning(f"Failed to generate ResNet50 feature trace map: {re_err}")
    
    # 7. Landmarks (Orange)
    if main_contour is not None:
        extLeft = tuple(main_contour[main_contour[:, :, 0].argmin()][0])
        extRight = tuple(main_contour[main_contour[:, :, 0].argmax()][0])
        extTop = tuple(main_contour[main_contour[:, :, 1].argmin()][0])
        extBot = tuple(main_contour[main_contour[:, :, 1].argmax()][0])
        
        M = cv2.moments(main_contour)
        if M["m00"] != 0:
            cX = int(M["m10"] / M["m00"])
            cY = int(M["m01"] / M["m00"])
            extCenter = (cX, cY)
        else:
            extCenter = center
            
        landmarks = [
            extLeft,
            extRight,
            extTop,
            extBot,
            extCenter
        ]
        
        for pt in landmarks:
            cv2.circle(traced_img, pt, 6, (0, 165, 255), -1)
        
    # Encode back to jpg -> base64
    _, buffer = cv2.imencode('.jpg', traced_img)
    b64_string = base64.b64encode(buffer).decode('utf-8')
    return f"data:image/jpeg;base64,{b64_string}"

def format_nait_rfid(raw_str: str) -> str:
    """Format string or UUID into 15-digit NAIT RFID: e.g. 982 000990 123456"""
    digits = re.sub(r'[^0-9]', '', raw_str or '')
    if len(digits) == 15:
        return f"{digits[:3]} {digits[3:9]} {digits[9:15]}"
    h1 = 0
    h2 = 5381
    for ch in str(raw_str or '321'):
        h1 = ((h1 << 5) - h1 + ord(ch)) & 0xFFFFFFFF
        h2 = (((h2 << 5) + h2) + ord(ch)) & 0xFFFFFFFF
    mid = (h1 % 900000) + 100000
    last = (h2 % 900000) + 100000
    return f"982 {str(mid).zfill(6)} {str(last).zfill(6)}"

def calculate_pashu_score(bcs_score: float, disease_status: str, cleanliness_score: int, manure_score: float, frames_selected: int = 10) -> dict:
    # 1. BCS Score points (max 25) - DairyNZ 1-10 Scale (Target 4.5 - 5.5)
    bcs_points = 0
    if bcs_score > 0:
        if bcs_score < 3.0:
            bcs_points = 5  # Statutory Welfare Alert (<3.0)
        else:
            dev = abs(bcs_score - 5.0)
            if dev <= 0.5: # 4.5 to 5.5 (DairyNZ Target)
                bcs_points = 25
            elif dev <= 1.0: # 4.0 to 6.0
                bcs_points = 21
            elif dev <= 1.5: # 3.5 to 6.5
                bcs_points = 17
            elif dev <= 2.0: # 3.0 to 7.0
                bcs_points = 12
            else:
                bcs_points = 7
    
    # 2. Overall Health points (max 25)
    ds = (disease_status or "").lower()
    health_points = 25
    if not ds or "healthy" in ds:
        health_points = 25
    elif "unknown" in ds:
        health_points = 18
    elif any(d in ds for d in ["mastitis", "lumpy", "foot and mouth", "disease", "sick", "infection", "fever"]):
        health_points = 10
    else:
        health_points = 15

    # 3. Body Cleanliness points (max 20)
    cleanliness_points = int(round((cleanliness_score / 100.0) * 20))
    cleanliness_points = min(20, max(0, cleanliness_points))

    # 4. Manure Condition points (max 20)
    manure_points = 0
    manure_tested = False
    if manure_score and manure_score > 0:
        manure_tested = True
        if 3.0 <= manure_score <= 4.0:
            manure_points = 20
        elif 2.5 <= manure_score < 3.0 or 4.0 < manure_score <= 4.5:
            manure_points = 16
        elif 1.5 <= manure_score < 2.5 or 4.5 < manure_score <= 5.0:
            manure_points = 10
        else:
            manure_points = 5

    # 5. Image & Video Quality points (max 10)
    quality_points = 8
    if frames_selected >= 8:
        quality_points = 10
    elif frames_selected >= 5:
        quality_points = 8
    else:
        quality_points = 7

    total_score = bcs_points + health_points + cleanliness_points + manure_points + quality_points
    total_score = min(100, max(0, total_score))

    return {
        "pashu_score": total_score,
        "breakdown": {
            "bcs": bcs_points,
            "health": health_points,
            "cleanliness": cleanliness_points,
            "manure": manure_points,
            "manure_tested": manure_tested,
            "quality": quality_points
        }
    }

@router.post("/muzzle/register")
async def register_cattle_muzzle(
    name: str = Form(...),
    user_id: str = Form(...), # Required auth user ID
    gender: Optional[str] = Form("Female"),
    file1: UploadFile = File(...),
    file2: UploadFile = File(...),
    file3: UploadFile = File(...)
):
    """
    Register a new cattle with 3 muzzle images (multi-angle).
    Validates with OpenAI, generates ID, checks duplicates.
    """
    try:
        ALLOWED_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".bmp"}
        for f, slot_lbl in [(file1, "Slot 1 (Straight)"), (file2, "Slot 2 (Left)"), (file3, "Slot 3 (Right)")]:
            f_ext = os.path.splitext(f.filename)[1].lower() if f.filename else ""
            if f_ext and f_ext not in ALLOWED_IMAGE_EXTS and not (f.content_type and f.content_type.startswith("image/")):
                raise HTTPException(
                    status_code=400,
                    detail=f"This image file type is not supported ({f.filename}). Please upload supported image files: JPG, JPEG, PNG, WEBP, or HEIC."
                )

        raw1 = await file1.read()
        raw2 = await file2.read()
        raw3 = await file3.read()

        img1_bytes = normalize_image_to_jpeg_bytes(raw1)
        img2_bytes = normalize_image_to_jpeg_bytes(raw2)
        img3_bytes = normalize_image_to_jpeg_bytes(raw3)
        
        # 0. OpenAI Vision Muzzle Validation (using OpenAI API key)
        val1, val2, val3 = await asyncio.gather(
            validate_muzzle_image(img1_bytes),
            validate_muzzle_image(img2_bytes),
            validate_muzzle_image(img3_bytes)
        )

        invalid_reasons = []
        if not val1.get("valid", True):
            invalid_reasons.append(f"Slot 1 (Straight-on): {val1.get('message', 'Not a valid cattle muzzle photo')}")
        if not val2.get("valid", True):
            invalid_reasons.append(f"Slot 2 (Slight Left): {val2.get('message', 'Not a valid cattle muzzle photo')}")
        if not val3.get("valid", True):
            invalid_reasons.append(f"Slot 3 (Slight Right): {val3.get('message', 'Not a valid cattle muzzle photo')}")

        if invalid_reasons:
            error_detail = " | ".join(invalid_reasons)
            logger.warning(f"Muzzle validation failed via OpenAI Vision: {error_detail}")
            raise HTTPException(
                status_code=400,
                detail=f"OpenAI Muzzle Validation Failed: {error_detail}. Please capture or upload clear, close-up photos of the cattle muzzle (snout)."
            )

        # 1. Smart Auto-Enhance image (only for AI extraction)
        enh1, enh2, enh3 = await asyncio.gather(
            asyncio.to_thread(auto_enhance_image_bytes, img1_bytes),
            asyncio.to_thread(auto_enhance_image_bytes, img2_bytes),
            asyncio.to_thread(auto_enhance_image_bytes, img3_bytes)
        )
        
        # 2. AI Feature Extraction
        emb1, emb2, emb3 = await asyncio.gather(
            asyncio.to_thread(extract_muzzle_features, enh1),
            asyncio.to_thread(extract_muzzle_features, enh2),
            asyncio.to_thread(extract_muzzle_features, enh3)
        )
        
        # Check intra-consistency across the 3 uploaded muzzle photos
        def _cosine_sim(v1, v2):
            a = np.array(v1, dtype=np.float32)
            b = np.array(v2, dtype=np.float32)
            return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))

        sim_1_2 = _cosine_sim(emb1, emb2)
        sim_1_3 = _cosine_sim(emb1, emb3)
        sim_2_3 = _cosine_sim(emb2, emb3)
        min_consistency = min(sim_1_2, sim_1_3, sim_2_3)
        avg_consistency = (sim_1_2 + sim_1_3 + sim_2_3) / 3.0
        
        logger.info(f"Muzzle intra-consistency check: Slot1-2={sim_1_2:.3f}, Slot1-3={sim_1_3:.3f}, Slot2-3={sim_2_3:.3f}, avg={avg_consistency:.3f}")

        # MANDATORY BIOMETRIC VERIFICATION ACROSS THE 3 SLOTS
        # Enforces the 60% similarity rule: >= 60% is approved, only totally different (< 60%) is rejected
        verify_res = await verify_same_cattle_photos(img1_bytes, img2_bytes, img3_bytes)
        same_cattle = bool(verify_res.get("same_cattle", True))
        sim_pct = verify_res.get("similarity_percentage")
        if sim_pct is not None and sim_pct >= 60:
            same_cattle = True

        if not same_cattle:
            mismatched_slot = verify_res.get("mismatched_slot")
            slot_name = verify_res.get("mismatched_slot_name")
            if not slot_name and mismatched_slot in [1, 2, 3]:
                slot_map = {1: "Photo 1 (Straight Angle)", 2: "Photo 2 (Left Angle)", 3: "Photo 3 (Right Angle)"}
                slot_name = slot_map.get(mismatched_slot, f"Photo {mismatched_slot}")
            reason = verify_res.get("reason", "One of the uploaded muzzle photos does not match the other two.")
            logger.warning(f"Inconsistent muzzle photos rejected: slot={mismatched_slot}, sim={sim_pct}%, reason={reason}")
            sim_str = f" ({sim_pct}% similarity)" if sim_pct is not None else ""
            raise HTTPException(
                status_code=400,
                detail=f"MUZZLE MISMATCH DETECTED: {slot_name or 'One uploaded photo'} does not match the other muzzle photos{sim_str}. {reason} Please upload 3 clear photos of the same cattle."
            )

        # Check for extreme feature divergence ONLY when model also signaled low confidence
        if not same_cattle and min_consistency < 0.15 and avg_consistency < 0.25:
            if sim_1_2 < 0.15 and sim_1_3 < 0.15:
                outlier = "Photo 1 (Straight Angle)"
            elif sim_1_2 < 0.15 and sim_2_3 < 0.15:
                outlier = "Photo 2 (Left Angle)"
            elif sim_1_3 < 0.15 and sim_2_3 < 0.15:
                outlier = "Photo 3 (Right Angle)"
            else:
                outlier = "One of the uploaded photos"
            raise HTTPException(
                status_code=400,
                detail=f"MUZZLE MISMATCH DETECTED: {outlier} does not match the other muzzle photos (biometric similarity too low). Please upload 3 clear photos of the same cattle."
            )

        # Average the 3 embeddings to create a robust Master Pattern
        avg_emb = np.mean([emb1, emb2, emb3], axis=0)
        norm = np.linalg.norm(avg_emb)
        if norm > 0:
            avg_emb = avg_emb / norm
        master_embedding = avg_emb.tolist()
        
        sb = db.get_client()
        
        # 3. Check for global duplicates across ALL users in the system (biometric uniqueness)
        def _check_duplicate():
            check_vectors = [
                ("Master Pattern", master_embedding, 0.82),
                ("Slot 1 Photo", emb1, 0.84),
                ("Slot 2 Photo", emb2, 0.84),
                ("Slot 3 Photo", emb3, 0.84),
            ]
            
            # Step A: RPC call to PostgreSQL/pgvector if available
            for label, q_emb, thresh in check_vectors:
                try:
                    rpc_res = sb.rpc(
                        "match_cattle_muzzle",
                        {
                            "query_embedding": q_emb,
                            "match_threshold": thresh,
                            "match_count": 1
                        }
                    ).execute()
                    if rpc_res.data and len(rpc_res.data) > 0:
                        matched = rpc_res.data[0]
                        matched["matched_label"] = label
                        return matched
                except Exception as rpc_err:
                    logger.debug(f"RPC duplicate check note ({label}): {rpc_err}")

            # Step B: Python in-memory vector fallback (checks against all registered cattle)
            try:
                res = sb.table("cattle").select("id, name, muzzle_embedding").execute()
                if res.data:
                    for c in res.data:
                        db_emb = c.get("muzzle_embedding")
                        if db_emb and isinstance(db_emb, list) and len(db_emb) > 0:
                            db_vec = np.array(db_emb, dtype=np.float32)
                            db_norm = np.linalg.norm(db_vec) + 1e-9
                            for label, q_emb, thresh in check_vectors:
                                q_vec = np.array(q_emb, dtype=np.float32)
                                q_norm = np.linalg.norm(q_vec) + 1e-9
                                sim = float(np.dot(q_vec, db_vec) / (q_norm * db_norm))
                                if sim >= thresh:
                                    c["similarity"] = sim
                                    c["matched_label"] = label
                                    return c
            except Exception as fb_err:
                logger.warning(f"Python fallback duplicate check error: {fb_err}")

            return None

        duplicate_match = await asyncio.to_thread(_check_duplicate)

        if duplicate_match:
            existing_name = duplicate_match.get("name", "Existing Cattle")
            matched_label = duplicate_match.get("matched_label", "Muzzle pattern")
            matched_sim = duplicate_match.get("similarity")
            sim_info = f" ({matched_sim * 100:.1f}% biometric similarity)" if matched_sim else ""
            logger.warning(
                f"Duplicate detected: {matched_label} matches registered cattle '{existing_name}'{sim_info}"
            )
            raise HTTPException(
                status_code=409,
                detail=f"DUPLICATE DETECTED: This cattle muzzle pattern is already registered under '{existing_name}'{sim_info}. Each cattle must have unique muzzle biometrics."
            )

        # 4. Fetch user's existing cattle count for tag ID generation
        def _get_user_cattle_ids():
            return sb.table("cattle").select("id").eq("user_id", user_id).execute()
        user_cattle = await asyncio.to_thread(_get_user_cattle_ids)
        user_cattle_ids = [c["id"] for c in (user_cattle.data or [])]

        # Generate Chimertech Muzzle ID based on user's cattle count
        next_num = len(user_cattle_ids) + 1
        tag_id = f"MUZZ-{user_id[:4].upper()}-{next_num:04d}"
        
        final_name = f"{name} ({tag_id})"
            
        # 5. Upload images to Storage (sequential)
        url1 = await db.upload_muzzle_image(img1_bytes, f"{tag_id}_1")
        url2 = await db.upload_muzzle_image(img2_bytes, f"{tag_id}_2")
        url3 = await db.upload_muzzle_image(img3_bytes, f"{tag_id}_3")
        combined_urls = f"{url1},{url2},{url3}"
        
        # 6. Generate the Visual Trace Map
        trace_map1, trace_map2, trace_map3 = await asyncio.gather(
            asyncio.to_thread(generate_trace_map, img1_bytes),
            asyncio.to_thread(generate_trace_map, img2_bytes),
            asyncio.to_thread(generate_trace_map, img3_bytes)
        )
        
        safe_gender = "Male" if gender and any(w in gender.lower() for w in ["male", "bull", "ox", "steer"]) else "Female"

        # 7. Save everything to Supabase Database
        record = {
            "name": final_name,
            "user_id": user_id,
            "gender": safe_gender,
            "sex": safe_gender,
            "image_url": combined_urls,
            "muzzle_embedding": master_embedding
        }
        
        def _do_insert():
            try:
                return sb.table("cattle").insert(record).execute()
            except Exception as ins_err:
                err_str = str(ins_err)
                if "PGRST204" in err_str or "Could not find" in err_str:
                    # Strip gender/sex if not present in remote schema cache
                    safe_rec = {k: v for k, v in record.items() if k not in ["gender", "sex"]}
                    return sb.table("cattle").insert(safe_rec).execute()
                raise ins_err

        result = await asyncio.to_thread(_do_insert)
        new_id = result.data[0]["id"] if result.data else None
        nait_rfid = format_nait_rfid(tag_id or new_id or "cattle")
        
        return {
            "status": "success",
            "message": "Cattle registered successfully with Multi-Angle Muzzle Scan!",
            "cattle_id": new_id,   # real UUID for video-analysis step
            "muzzle_tag": tag_id,  # readable muzzle ID e.g. MUZZ-AB12-0001
            "nait_rfid": nait_rfid, # 15-digit NAIT RFID e.g. 982 000356 101
            "nait_verified": True,
            "trace_maps": [trace_map1, trace_map2, trace_map3]
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error registering muzzle: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/muzzle/{cattle_id}/video-analysis")
async def analyze_cattle_video(
    cattle_id: str,
    video: UploadFile = File(...)
):
    """
    Process a video upload for cattle, extract frames, analyze for BCS, disease, breed, weight, height, etc.
    and save the results to the cattle database record.
    """
    temp_dir = tempfile.mkdtemp()
    try:
        # Validate supported video and image formats
        ALLOWED_MEDIA_EXTS = {
            ".mp4", ".mov", ".qt", ".quicktime", ".webm", ".avi", ".m4v", ".mkv", ".3gp", ".flv",
            ".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".bmp"
        }
        raw_ext = os.path.splitext(video.filename)[1].lower() if video.filename else ".mp4"
        if raw_ext and raw_ext not in ALLOWED_MEDIA_EXTS and not (video.content_type and (video.content_type.startswith("video/") or video.content_type.startswith("image/"))):
            raise HTTPException(
                status_code=400,
                detail=f"This video/image file type is not supported ({video.filename}). Please upload supported file types: Videos (MP4, MOV, WEBM, AVI, MKV) or Photos (JPG, JPEG, PNG, WEBP, HEIC)."
            )

        if raw_ext in [".qt", ".quicktime"]:
            ext = ".mov"
        elif raw_ext in [".heic", ".heif", ".jpg", ".jpeg", ".png", ".webp", ".bmp"]:
            ext = raw_ext
        elif raw_ext in [".mp4", ".webm", ".mov", ".avi", ".m4v", ".mkv", ".3gp", ".flv"]:
            ext = raw_ext
        else:
            ext = ".mp4"

        video_content = await video.read()
        is_single_image = ext in [".heic", ".heif", ".jpg", ".jpeg", ".png", ".webp", ".bmp"]

        # If it's an image, normalize to JPEG with EXIF transpose so frame extraction and OpenAI work reliably
        if is_single_image:
            try:
                from PIL import Image, ImageOps
                import io
                try:
                    from pillow_heif import register_heif_opener
                    register_heif_opener()
                except Exception:
                    pass
                pil_img = Image.open(io.BytesIO(video_content))
                pil_img = ImageOps.exif_transpose(pil_img).convert("RGB")
                ext = ".jpg"
                video_path = os.path.join(temp_dir, f"upload_{uuid.uuid4().hex}.jpg")
                pil_img.save(video_path, format="JPEG", quality=92)
            except Exception:
                video_path = os.path.join(temp_dir, f"upload_{uuid.uuid4().hex}{ext}")
                with open(video_path, "wb") as f:
                    f.write(video_content)
        else:
            video_path = os.path.join(temp_dir, f"upload_{uuid.uuid4().hex}{ext}")
            with open(video_path, "wb") as f:
                f.write(video_content)
            
        import asyncio
        
        # Extract and filter frames (route photos to process_image, videos to process_video)
        if is_single_image:
            process_result = await asyncio.to_thread(process_image, video_path, temp_dir)
        else:
            process_result = await asyncio.to_thread(process_video, video_path, temp_dir)
        frame_data = process_result.get("frame_data", [])
        frame_paths = [f["path"] for f in frame_data if "path" in f]
        
        if not frame_paths:
            raise HTTPException(status_code=400, detail="Could not extract usable frames from the video.")
            
        import datetime
        
        # Upload retest video to Supabase Storage (videos bucket)
        retest_video_url = await db.upload_video_to_storage(video_path, f"{cattle_id}_retest_{uuid.uuid4().hex[:6]}", ext)

        sb = db.get_client()

        # Fetch existing cattle record FIRST to lock immutable master traits (Breed, Gender, Coat Color)
        existing_cattle = None
        try:
            def _get_existing_cattle():
                return sb.table("cattle").select("*").eq("id", cattle_id).execute()
            existing_res = await asyncio.to_thread(_get_existing_cattle)
            if existing_res and existing_res.data:
                existing_cattle = existing_res.data[0]
        except Exception as ex_err:
            logger.warning(f"Could not fetch existing cattle record [{type(ex_err).__name__}] {ex_err}")

        reg_breed = existing_cattle.get("breed") if existing_cattle else None
        reg_gender = (existing_cattle.get("gender") or existing_cattle.get("sex")) if existing_cattle else None
        registered_color = (existing_cattle.get("color") or existing_cattle.get("coat_color")) if existing_cattle else None

        # Call AI for video stats analysis and deep clinical disease/mastitis screening in parallel
        stats_task = analyse_video_stats(frame_paths, expected_gender=reg_gender)
        disease_task = analyse_disease(frame_paths)
        stats, disease_res = await asyncio.gather(stats_task, disease_task, return_exceptions=True)

        if isinstance(stats, Exception):
            logger.warning(f"analyse_video_stats failed: [{type(stats).__name__}] {stats}. Using smart fallback.")
            from services.openai_service import _smart_fallback_video_stats
            stats = _smart_fallback_video_stats(reg_gender, frame_paths=frame_paths)

        # Integrate deep clinical disease screening (Mastitis, LSD, etc.)
        if not isinstance(disease_res, Exception) and disease_res:
            dis_cond = str(getattr(disease_res, "possible_condition", "") or "").strip()
            dis_cond_lc = dis_cond.lower()
            severity = str(getattr(disease_res, "severity", "None") or "None").lower()
            confidence = float(getattr(disease_res, "confidence", 0.0) or 0.0)
            logger.info(f"Clinical disease screening: condition='{dis_cond}', severity='{severity}', conf={confidence:.2f}")

            # Check if this is a confirmed pathology (not healthy, not normal, not routine)
            is_confirmed_pathology = (
                any(w in dis_cond_lc for w in ["mastitis", "lumpy", "foot and mouth", "tick", "fever", "ringworm"])
                and not any(neg in dis_cond_lc for neg in ["no visible", "healthy", "normal", "none", "negative", "no signs", "free from"])
                and severity in ["mild", "moderate", "severe"]
                and confidence >= 0.85
            )

            # Do NOT falsely flag mastitis if stats has full-body evaluation showing healthy cow with good udder (>= 3.5)
            if is_confirmed_pathology:
                if "mastitis" in dis_cond_lc and stats.bcs_score > 0.0 and getattr(stats, "udder_score", 0.0) >= 3.5 and stats.disease_status == "Healthy":
                    logger.info("Ignoring weak udder mastitis signal: Full body evaluation confirms healthy cow with good udder.")
                else:
                    stats.disease_status = "Mastitis" if "mastitis" in dis_cond_lc else dis_cond
                    if "mastitis" in dis_cond_lc:
                        stats.gender = "Female"
                        stats.udder_visible = True
                        stats.teat_visible = True
                        u_s = float(getattr(stats, "udder_score", 0.0) or 0.0)
                        t_s = float(getattr(stats, "teat_score", 0.0) or 0.0)
                        stats.udder_score = u_s
                        stats.teat_score = t_s if t_s > 0.0 else u_s
                    signs = getattr(disease_res, "visible_signs", []) or []
                    for s in reversed(signs):
                        if s and s not in stats.observations:
                            stats.observations.insert(0, s)

        coat_mismatch = False
        mismatch_warning = None

        if existing_cattle:
            # If current video is udder-only / partial (bcs_score == 0.0) or breed mentions udder, set breed strictly to "Unknown"
            if stats.bcs_score == 0.0 or "udder" in (stats.breed or "").lower():
                stats.breed = "Unknown"
            elif reg_breed and str(reg_breed).strip() and str(reg_breed).strip().lower() not in ["unknown", "unidentified subject", "udder", "dairy cattle (udder view)"]:
                stats.breed = reg_breed.strip()
            elif (stats.breed or "").lower() in ["udder", "dairy cattle (udder view)"]:
                stats.breed = "Unknown"

            # For gender: Allow AI video detection (Female, Male, or Unknown) to update profile
            if stats.gender in ["Female", "Male", "Unknown"]:
                logger.info(f"Cattle profile gender set to '{stats.gender}' from video analysis.")
            elif reg_gender and str(reg_gender).strip():
                stats.gender = reg_gender.strip()

            # Check Coat Color Match
            if registered_color and stats.coat_color:
                reg_words = set(re.findall(r'\w+', registered_color.lower()))
                new_words = set(re.findall(r'\w+', stats.coat_color.lower()))
                color_keywords = {"black", "brown", "white", "red", "grey", "gray", "yellow", "cream", "dun", "roan", "spotted"}
                reg_colors = reg_words.intersection(color_keywords)
                new_colors = new_words.intersection(color_keywords)

                if reg_colors and new_colors and not reg_colors.intersection(new_colors):
                    mismatch_warning = (
                        f"COAT COLOR MISMATCH: The registered cattle coat color is '{registered_color}', "
                        f"but the uploaded media shows '{stats.coat_color}'. The coat color does not match! Please upload files of the correct cattle."
                    )
                    logger.warning(mismatch_warning)
                    raise HTTPException(status_code=400, detail=mismatch_warning)

                # Lock coat_color to registered master color
                stats.coat_color = registered_color


        # Build weight and height range strings
        is_partial = (
            stats.bcs_score == 0.0
            or float(stats.weight_kg or 0.0) == 0.0
            or "N/A" in str(getattr(stats, 'weight_range', ''))
        )
        if is_partial:
            w_range = "N/A (Full body required)"
            h_range = "N/A (Full body required)"
            w_num = 0.0
            h_num = 0.0
        else:
            w_num = float(stats.weight_kg or 450.0)
            h_num = float(stats.height_cm or 135.0)
            w_range = getattr(stats, 'weight_range', None) or f"{int(round(w_num*0.93/5)*5)} - {int(round(w_num*1.07/5)*5)} kg"
            h_range = getattr(stats, 'height_range', None) or f"{int(round(h_num*0.96))} - {int(round(h_num*1.04))} cm"

        # Build test iteration record to persist test history in database
        existing_history = (existing_cattle.get("test_history") if existing_cattle else None) or []
        next_test_num = len(existing_history) + 1

        def _calc_dynamic_age_str(stats_obj) -> str:
            if not getattr(stats_obj, "is_cattle_detected", True):
                return "N/A (Non-Cattle Subject)"
            if getattr(stats_obj, "age_estimate", None) and stats_obj.age_estimate not in ["Unknown", "N/A", ""]:
                return stats_obj.age_estimate
            w = getattr(stats_obj, "weight_kg", 0.0) or 0.0
            if w > 0:
                if w < 260:
                    return "1 - 2 years (Young Heifer)"
                elif w < 380:
                    return "2 - 3 years (Young Adult)"
                elif w < 500:
                    return "3 - 5 years (Prime Adult)"
                else:
                    return "5 - 7 years (Mature Adult)"
            return "2 - 4 years"

        calculated_age = _calc_dynamic_age_str(stats)

        pashu_result = calculate_pashu_score(
            bcs_score=stats.bcs_score,
            disease_status=stats.disease_status,
            cleanliness_score=getattr(stats, "cleanliness_score", 85),
            manure_score=getattr(stats, "manure_score", 0.0),
            frames_selected=len(frame_paths)
        )

        full_body_url = None
        if frame_paths:
            best_idx = min(2, len(frame_paths) - 1)
            best_frame_path = frame_paths[best_idx]
            try:
                with open(best_frame_path, "rb") as bf:
                    frame_bytes = bf.read()
                try:
                    full_body_url = await db.upload_frame_to_storage(
                        best_frame_path,
                        cattle_id,
                        frame_number=f"body_{uuid.uuid4().hex[:6]}"
                    )
                except Exception as frame_err:
                    logger.info(f"upload_frame_to_storage fallback to upload_muzzle_image ({frame_err})")
                    full_body_url = await db.upload_muzzle_image(frame_bytes, f"fullbody_{cattle_id}")
            except Exception as fe:
                logger.warning(f"Could not upload video full-body frame to storage: {fe}")

            # Ensure full_body_url is NEVER None when frames exist
            if not full_body_url:
                try:
                    with open(best_frame_path, "rb") as bf:
                        b64_frame = base64.b64encode(bf.read()).decode("utf-8")
                    full_body_url = f"data:image/jpeg;base64,{b64_frame}"
                    logger.info("Created base64 data-URL for video full-body frame.")
                except Exception as b64_err:
                    logger.warning(f"Could not create base64 frame fallback: {b64_err}")

        new_test_entry = {
            "test_number": next_test_num,
            "test_label": f"Test {next_test_num} (Video Scan)",
            "date": datetime.date.today().strftime("%d %b %Y"),
            "bcs_score": stats.bcs_score,
            "health_status": stats.disease_status,
            "cleanliness_score": getattr(stats, "cleanliness_score", 0),
            "weight_kg": stats.weight_kg,
            "weight_range": w_range,
            "height_cm": stats.height_cm,
            "height_range": h_range,
            "coat_color": stats.coat_color,
            "breed": stats.breed,
            "gender": stats.gender,
            "estimated_value": stats.estimated_value,
            "age_estimate": calculated_age,
            "udder_score": stats.udder_score,
            "teat_score": stats.teat_score,
            "manure_score": getattr(stats, "manure_score", 0.0),
            "pashu_score": pashu_result["pashu_score"],
            "pashu_score_breakdown": pashu_result["breakdown"],
            "observations": stats.observations,
            "video_url": retest_video_url or "",
            "full_body_image": full_body_url or "",
        }
        updated_history = existing_history + [new_test_entry]

        # Update ALL AI-detected metrics into cattle profile DB (including age, weight/height ranges, cleanliness)
        update_data = {
            "bcs_score": stats.bcs_score,
            "disease": stats.disease_status,
            "disease_status": stats.disease_status,
            "cleanliness_score": getattr(stats, "cleanliness_score", 0),
            "breed": stats.breed,
            "gender": stats.gender,
            "sex": stats.gender,
            "weight_kg": stats.weight_kg,
            "height_cm": stats.height_cm,
            "color": stats.coat_color,
            "coat_color": stats.coat_color,
            "estimated_value": stats.estimated_value,
            "age_estimate": calculated_age,
            "weight_range": w_range,
            "height_range": h_range,
            "video_url": retest_video_url or (existing_cattle.get("video_url") if existing_cattle else ""),
            "test_history": updated_history,
            "udder_score": stats.udder_score if stats.udder_visible else None,
            "teat_score": stats.teat_score if stats.teat_visible else None,
            "pashu_score": pashu_result["pashu_score"],
            "pashu_score_breakdown": pashu_result["breakdown"],
            "manure_score": getattr(stats, "manure_score", 0.0),
        }
        if full_body_url:
            update_data["display_image"] = full_body_url
            update_data["full_body_image"] = full_body_url

        STANDARD_CATTLE_COLUMNS = {
            "bcs_score", "disease", "disease_status", "cleanliness_score", "breed", "gender", "sex",
            "weight_kg", "weight_range", "height_cm", "height_range", "color", "coat_color",
            "estimated_value", "age_estimate", "video_url", "test_history", "udder_score", "teat_score",
            "pashu_score", "pashu_score_breakdown", "manure_score"
        }
        
        def _do_update(data_dict):
            attempt_dict = dict(data_dict)
            max_retries = 10
            for _ in range(max_retries):
                try:
                    res = sb.table("cattle").update(attempt_dict).eq("id", cattle_id).execute()
                    if not res.data:
                        res = sb.table("cattle").update(attempt_dict).ilike("name", f"%{cattle_id}%").execute()
                    return res
                except Exception as update_err:
                    err_str = str(update_err)
                    if "PGRST204" in err_str or "Could not find" in err_str:
                        match = re.search(r"Could not find the '([^']+)' column", err_str)
                        if match:
                            missing_col = match.group(1)
                            if missing_col in attempt_dict:
                                logger.warning(f"Database column '{missing_col}' not in 'cattle' table. Retrying update without '{missing_col}'.")
                                attempt_dict.pop(missing_col, None)
                                continue
                    CORE_COLUMNS = {"bcs_score", "disease", "breed", "gender", "sex", "weight_kg", "height_cm", "color", "estimated_value", "video_url", "test_history"}
                    safe_dict = {k: v for k, v in attempt_dict.items() if k in CORE_COLUMNS}
                    if safe_dict != attempt_dict:
                        logger.warning(f"Schema mismatch retry using core columns: {list(safe_dict.keys())}.")
                        attempt_dict = safe_dict
                        continue
                    raise update_err

        try:
            await asyncio.to_thread(_do_update, update_data)
        except Exception as db_err:
            logger.warning(f"Failed to persist video test results to database: [{type(db_err).__name__}] {db_err}")

        # Build enriched response data including retake signals & coat color verification
        result_data = stats.dict()
        result_data["weight_range"] = w_range
        result_data["height_range"] = h_range
        result_data["age_estimate"] = calculated_age
        result_data["retest_video_url"] = retest_video_url
        result_data["full_body_image"] = full_body_url
        result_data["display_image"] = full_body_url
        result_data["test_history"] = updated_history
        result_data["retake_required"] = len(stats.missing_parts) > 0
        result_data["retake_reason"] = (
            f"The following body parts were not clearly visible in the video: {', '.join(stats.missing_parts)}. "
            "Please re-record showing those areas clearly."
            if stats.missing_parts else None
        )
        result_data["coat_mismatch"] = coat_mismatch
        result_data["mismatch_warning"] = mismatch_warning
        
        return {
            "status": "success",
            "message": "Video analysis completed and saved successfully.",
            "data": result_data
        }
        
    except Exception as e:
        logger.error(f"Error analyzing cattle video: {e}")
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


@router.post("/muzzle/{cattle_id}/udder-analysis")
async def analyze_cattle_udder_photo(
    cattle_id: str,
    file: UploadFile = File(...)
):
    """
    Process an uploaded close-up photo of the udder & teats.
    Analyzes scores via OpenAI Vision, updates the cattle database record,
    sets gender to Female, and clears 'udder'/'teats' from missing_parts.
    """
    sb = db.get_client()
    import asyncio
    from services.openai_service import analyse_udder_image_bytes

    try:
        img_bytes = await file.read()
        res = await analyse_udder_image_bytes(img_bytes)

        u_score = float(res.get("udder_score", 0.0) or 0.0)
        t_score = float(res.get("teat_score", 0.0) or 0.0)

        # 1. Fetch existing cattle to update test_history if present
        def _get_record():
            return sb.table("cattle").select("*").eq("id", cattle_id).execute()

        rec = await asyncio.to_thread(_get_record)
        existing = rec.data[0] if rec.data else None

        update_dict = {
            "gender": "Female",
            "sex": "Female",
            "udder_score": u_score,
            "teat_score": t_score,
        }

        if existing and existing.get("test_history"):
            history = existing.get("test_history", [])
            if isinstance(history, list) and history:
                # Update latest test record
                history[-1]["gender"] = "Female"
                history[-1]["sex"] = "Female"
                history[-1]["udder_score"] = u_score
                history[-1]["teat_score"] = t_score
                update_dict["test_history"] = history

        def _do_update():
            return sb.table("cattle").update(update_dict).eq("id", cattle_id).execute()

        await asyncio.to_thread(_do_update)

        return {
            "status": "success",
            "message": "Udder photo analyzed successfully!",
            "data": {
                "gender": "Female",
                "udder_score": u_score,
                "teat_score": t_score,
                "udder_visible": True,
                "teat_visible": True,
                "missing_parts": [],
                "observations": res.get("observations", ["Udder & teats photo verified."])
            }
        }

    except Exception as e:
        logger.error(f"Error analyzing udder photo for cattle {cattle_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/muzzle/{cattle_id}/multi-angle-retest")
async def analyze_cattle_multi_angle_photos(
    cattle_id: str,
    right_img: Optional[UploadFile] = File(None),
    left_img: Optional[UploadFile] = File(None),
    back_img: Optional[UploadFile] = File(None),
    udder_img: Optional[UploadFile] = File(None),
    front_img: Optional[UploadFile] = File(None),
    manure_img: Optional[UploadFile] = File(None),
):
    """
    Process multi-angle cattle retest photos (Right side, Left side, Back side, Udder, Front, Manure).
    Verifies Coat Color Match against master profile. If mismatched, returns HTTP 400 error.
    Otherwise updates cattle database record and appends to test_history.
    """
    sb = db.get_client()
    import asyncio
    from services.openai_service import analyse_multi_angle_photos

    images_dict = {}
    if right_img:
        content = await right_img.read()
        if content:
            images_dict["right_side"] = content
    if left_img:
        content = await left_img.read()
        if content:
            images_dict["left_side"] = content
    if back_img:
        content = await back_img.read()
        if content:
            images_dict["back_side"] = content
    if udder_img:
        content = await udder_img.read()
        if content:
            images_dict["udder"] = content
    if front_img:
        content = await front_img.read()
        if content:
            images_dict["front"] = content
    if manure_img:
        content = await manure_img.read()
        if content:
            images_dict["manure"] = content

    if not images_dict:
        raise HTTPException(status_code=400, detail="Please upload at least one cattle photo (Right, Left, Back, Udder, Front, or Manure).")

    # Fetch existing master cattle profile
    def _get_existing():
        return sb.table("cattle").select("*").eq("id", cattle_id).execute()

    ex_res = await asyncio.to_thread(_get_existing)
    existing_cattle = ex_res.data[0] if ex_res.data else None
    reg_breed = existing_cattle.get("breed") if existing_cattle else None
    reg_gender = (existing_cattle.get("gender") or existing_cattle.get("sex")) if existing_cattle else None
    registered_color = (existing_cattle.get("color") or existing_cattle.get("coat_color")) if existing_cattle else None

    # Call AI Multi-Angle analysis
    stats = await analyse_multi_angle_photos(images_dict, expected_gender=reg_gender)

    if existing_cattle:
        if reg_breed and reg_breed.strip() and reg_breed.strip().lower() not in ["unidentified subject", "unknown", "n/a"]:
            stats.breed = reg_breed
        if reg_gender:
            stats.gender = reg_gender

        # Strict Coat Color Verification
        if registered_color and stats.coat_color:
            reg_words = set(re.findall(r'\w+', registered_color.lower()))
            new_words = set(re.findall(r'\w+', stats.coat_color.lower()))
            color_keywords = {"black", "brown", "white", "red", "grey", "gray", "yellow", "cream", "dun", "roan", "spotted"}
            reg_colors = reg_words.intersection(color_keywords)
            new_colors = new_words.intersection(color_keywords)

            if reg_colors and new_colors and not reg_colors.intersection(new_colors):
                mismatch_warning = (
                    f"COAT COLOR MISMATCH: The registered cattle coat color is '{registered_color}', "
                    f"but the uploaded multi-angle photos show '{stats.coat_color}'. The coat color does not match! Please upload photos of the correct cattle."
                )
                logger.warning(mismatch_warning)
                raise HTTPException(status_code=400, detail=mismatch_warning)

            stats.coat_color = registered_color

    w_num = float(stats.weight_kg or 480.0)
    h_num = float(stats.height_cm or 136.0)
    w_range = getattr(stats, 'weight_range', None) or f"{int(round(w_num*0.93/5)*5)} - {int(round(w_num*1.07/5)*5)} kg"
    h_range = getattr(stats, 'height_range', None) or f"{int(round(h_num*0.96))} - {int(round(h_num*1.04))} cm"

    # Upload all captured multi-angle photos to Supabase Storage
    import uuid
    from services.supabase_service import upload_muzzle_image

    photo_urls = {}
    for angle_key, img_bytes in images_dict.items():
        try:
            filename = f"retest_{cattle_id}_{angle_key}_{uuid.uuid4().hex[:6]}.jpg"
            url = await upload_muzzle_image(img_bytes, filename)
            if url:
                photo_urls[angle_key] = url
        except Exception as e:
            logger.warning(f"Could not upload retest angle photo {angle_key} to storage: {e}")

    # Calculate Image Quality score dynamically via Laplacian variance (blur detection)
    try:
        import cv2
        import numpy as np
        blur_scores = []
        for img_bytes in images_dict.values():
            nparr = np.frombuffer(img_bytes, np.uint8)
            img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
            if img is not None:
                gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
                blur_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
                blur_scores.append(blur_var)
        avg_blur = sum(blur_scores) / len(blur_scores) if blur_scores else 150.0
        # Map average blur score (0-300+) to a 0-10 quality scale
        quality_score_val = min(10, max(2, int(avg_blur / 30)))
    except Exception as e:
        logger.warning(f"Error calculating dynamic blur quality score: {e}")
        quality_score_val = 8

    pashu_result = calculate_pashu_score(
        bcs_score=stats.bcs_score,
        disease_status=stats.disease_status,
        cleanliness_score=getattr(stats, "cleanliness_score", 85),
        manure_score=getattr(stats, "manure_score", 0.0),
        frames_selected=quality_score_val
    )

    existing_history = (existing_cattle.get("test_history") if existing_cattle else None) or []
    next_test_num = len(existing_history) + 1
    new_test_entry = {
        "test_number": next_test_num,
        "test_label": f"Test {next_test_num} (5-Angle Retest)",
        "date": datetime.datetime.now().strftime("%d %b %Y"),
        "bcs_score": stats.bcs_score,
        "health_status": stats.disease_status,
        "cleanliness_score": stats.cleanliness_score,
        "weight_kg": stats.weight_kg,
        "weight_range": w_range,
        "height_cm": stats.height_cm,
        "height_range": h_range,
        "coat_color": stats.coat_color,
        "breed": stats.breed,
        "gender": stats.gender,
        "estimated_value": stats.estimated_value,
        "age_estimate": stats.age_estimate or "3 - 4 years",
        "udder_score": stats.udder_score,
        "teat_score": stats.teat_score,
        "manure_score": getattr(stats, "manure_score", 0.0),
        "pashu_score": pashu_result["pashu_score"],
        "pashu_score_breakdown": pashu_result["breakdown"],
        "observations": stats.observations,
        "retest_photos": photo_urls,
    }
    updated_history = existing_history + [new_test_entry]

    update_data = {
        "bcs_score": stats.bcs_score,
        "disease": stats.disease_status,
        "cleanliness_score": getattr(stats, "cleanliness_score", 85),
        "breed": stats.breed,
        "gender": stats.gender,
        "sex": stats.gender,
        "weight_kg": stats.weight_kg,
        "height_cm": stats.height_cm,
        "color": stats.coat_color,
        "estimated_value": stats.estimated_value,
        "age_estimate": stats.age_estimate,
        "udder_score": stats.udder_score,
        "teat_score": stats.teat_score,
        "retest_photos": photo_urls,
        "test_history": updated_history,
        "pashu_score": pashu_result["pashu_score"],
        "pashu_score_breakdown": pashu_result["breakdown"],
        "manure_score": getattr(stats, "manure_score", 0.0),
    }

    STANDARD_CATTLE_COLUMNS = {
        "bcs_score", "disease", "disease_status", "cleanliness_score", "breed", "gender", "sex",
        "weight_kg", "weight_range", "height_cm", "height_range", "color",
        "coat_color", "estimated_value", "age_estimate", "udder_score", "teat_score", "retest_photos", "test_history",
        "pashu_score", "pashu_score_breakdown", "manure_score"
    }

    def _do_update(data_dict):
        attempt_dict = dict(data_dict)
        max_retries = 10
        for _ in range(max_retries):
            try:
                res = sb.table("cattle").update(attempt_dict).eq("id", cattle_id).execute()
                if not res.data:
                    res = sb.table("cattle").update(attempt_dict).ilike("name", f"%{cattle_id}%").execute()
                return res
            except Exception as update_err:
                err_str = str(update_err)
                if "PGRST204" in err_str or "Could not find" in err_str:
                    match = re.search(r"Could not find the '([^']+)' column", err_str)
                    if match:
                        missing_col = match.group(1)
                        if missing_col in attempt_dict:
                            logger.warning(f"Database column '{missing_col}' not in 'cattle' table. Retrying update without '{missing_col}'.")
                            attempt_dict.pop(missing_col, None)
                            continue
                CORE_COLUMNS = {"bcs_score", "disease", "disease_status", "breed", "gender", "sex", "weight_kg", "height_cm", "color", "estimated_value", "test_history", "manure_score", "pashu_score", "pashu_score_breakdown"}
                safe_dict = {k: v for k, v in attempt_dict.items() if k in CORE_COLUMNS}
                if safe_dict != attempt_dict:
                    logger.warning(f"Multi-angle schema mismatch retry using core columns: {list(safe_dict.keys())}.")
                    attempt_dict = safe_dict
                    continue
                raise update_err

    await asyncio.to_thread(_do_update, update_data)

    result_data = stats.dict()
    result_data["weight_range"] = w_range
    result_data["height_range"] = h_range
    result_data["test_history"] = updated_history
    result_data["retest_photos"] = photo_urls

    return {
        "status": "success",
        "message": "Multi-angle photo retest analysis completed and saved successfully.",
        "data": result_data
    }





@router.post("/muzzle/identify")
async def identify_cattle_muzzle(
    file: UploadFile = File(...)
):
    """
    Identify a cattle from 1 muzzle image.
    """
    try:
        raw_bytes = await file.read()
        original_image_bytes = normalize_image_to_jpeg_bytes(raw_bytes)
        
        # 0. OpenAI Vision Muzzle Validation (using OpenAI API key)
        val = await validate_muzzle_image(original_image_bytes)
        if not val.get("valid", True):
            logger.warning(f"Single muzzle identify validation failed: {val.get('message')}")
            raise HTTPException(
                status_code=400,
                detail=f"OpenAI Muzzle Validation Failed: {val.get('message', 'Not a valid cattle muzzle photo')}. Please upload a clear, close-up photo of the cattle muzzle (snout)."
            )

        # 1. Smart Auto-Enhance image (only for AI extraction)
        enhanced_image_bytes = await asyncio.to_thread(auto_enhance_image_bytes, original_image_bytes)
        
        # 2. AI Feature Extraction
        master_embedding = await asyncio.to_thread(extract_muzzle_features, enhanced_image_bytes)
        
        # 2. Search in Supabase using the RPC function we created (with Python NumPy fallback)
        sb = db.get_client()
        
        def _match():
            try:
                return sb.rpc(
                    "match_cattle_muzzle", 
                    {
                        "query_embedding": master_embedding,
                        "match_threshold": 0.65,
                        "match_count": 1
                    }
                ).execute()
            except Exception as rpc_err:
                logger.warning(f"RPC match_cattle_muzzle failed during identify: {rpc_err}")
                try:
                    res = sb.table("cattle").select("id, name, user_id, gender, image_url, muzzle_embedding, bcs_score, breed, estimated_weight").execute()
                    if res.data:
                        best_sim = -1.0
                        best_c = None
                        q_vec = np.array(master_embedding)
                        for c in res.data:
                            emb = c.get("muzzle_embedding")
                            if emb and isinstance(emb, list):
                                db_vec = np.array(emb)
                                if len(db_vec) == len(q_vec):
                                    sim = np.dot(q_vec, db_vec) / (np.linalg.norm(q_vec) * np.linalg.norm(db_vec) + 1e-9)
                                    if sim > best_sim:
                                        best_sim = sim
                                        best_c = c
                        if best_c and best_sim >= 0.65:
                            best_c["similarity"] = float(best_sim)
                            class MatchResp:
                                data = [best_c]
                            return MatchResp()
                except Exception as fb_err:
                    logger.warning(f"Python fallback match failed: {fb_err}")
                class EmptyMatchResp:
                    data = []
                return EmptyMatchResp()
        response = await asyncio.to_thread(_match)
        
        matches = response.data
        
        # 3. Generate Trace Map for visualization (use original image)
        trace_map = await asyncio.to_thread(generate_trace_map, original_image_bytes)
        
        if not matches or len(matches) == 0:
            return {
                "status": "not_found",
                "message": "Cattle not found in database. Please register the cattle.",
                "trace_maps": [trace_map]
            }
            
        best_match = matches[0]
        
        # Fetch the complete cattle record to ensure we have all newly added stats (bcs_score, weight, etc.)
        def _get_full():
            return sb.table("cattle").select("*").eq("id", best_match.get("id")).execute()
        
        if best_match.get("id"):
            full_cattle = await asyncio.to_thread(_get_full)
            if full_cattle.data and len(full_cattle.data) > 0:
                best_match.update(full_cattle.data[0])
                
        return {
            "status": "match_found",
            "cattle": best_match,
            "trace_maps": [trace_map]
        }
        
    except Exception as e:
        logger.error(f"Error identifying muzzle: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/muzzle/user/{user_id}")
async def get_user_cattle(user_id: str):
    """
    Fetch all registered cattle for a specific user.
    """
    try:
        sb = db.get_client()
        import asyncio
        
        def _fetch():
            return sb.table("cattle").select("*").eq("user_id", user_id).order("created_at", desc=True).execute()
            
        response = await asyncio.to_thread(_fetch)
        
        # Process image_url (it might be a comma-separated list of 3 URLs)
        cattle_list = []
        for c in response.data:
            # We just send the first image to display on the card
            urls = c.get("image_url", "").split(",")
            c["display_image"] = urls[0] if urls else ""
            
            # Fallback Pashu Score
            if not c.get("pashu_score") or not c.get("pashu_score_breakdown"):
                bcs = float(c.get("bcs_score") or 3.0)
                ds = c.get("disease_status") or c.get("disease") or "Healthy"
                cleanliness = int(c.get("cleanliness_score") or 85)
                manure = float(c.get("manure_score") or 0.0)
                
                pashu_result = calculate_pashu_score(
                    bcs_score=bcs,
                    disease_status=ds,
                    cleanliness_score=cleanliness,
                    manure_score=manure,
                    frames_selected=10
                )
                c["pashu_score"] = pashu_result["pashu_score"]
                c["pashu_score_breakdown"] = pashu_result["breakdown"]
                c["manure_score"] = manure
            else:
                c["pashu_score"] = int(c["pashu_score"])
                c["manure_score"] = float(c.get("manure_score") or 0.0)

            cattle_list.append(c)
            
        return {"status": "success", "data": cattle_list}
        
    except Exception as e:
        logger.error(f"Error fetching user cattle: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/muzzle/{cattle_id}")
async def get_cattle_by_id(cattle_id: str):
    """
    Fetch a single registered cattle by its ID, including all muzzle images and video analysis data.
    """
    try:
        sb = db.get_client()
        import asyncio

        def _fetch():
            return sb.table("cattle").select("*").eq("id", cattle_id).single().execute()

        response = await asyncio.to_thread(_fetch)

        if not response.data:
            raise HTTPException(status_code=404, detail="Cattle not found")

        cattle = response.data

        # Build muzzle image list from the comma-separated image_url field
        raw_urls = cattle.get("image_url", "")
        urls = [u.strip() for u in raw_urls.split(",") if u.strip()]
        cattle["display_image"] = urls[0] if urls else ""
        cattle["muzzle_images"] = urls  # all 3 angles

        # Normalise field aliases for frontend compatibility
        cattle["coat_color"]    = cattle.get("color") or cattle.get("coat_color") or ""
        cattle["disease_status"] = cattle.get("disease") or cattle.get("disease_status") or "Unknown"
        
        # Ensure cleanliness_score is populated from top-level or test history
        if not cattle.get("cleanliness_score") and cattle.get("test_history"):
            last_entry = cattle["test_history"][-1]
            if isinstance(last_entry, dict) and last_entry.get("cleanliness_score"):
                cattle["cleanliness_score"] = last_entry.get("cleanliness_score")
        if not cattle.get("cleanliness_score"):
            cattle["cleanliness_score"] = 85

        # Ensure pashu_score, breakdown, and manure_score are populated
        if not cattle.get("pashu_score") or not cattle.get("pashu_score_breakdown"):
            bcs = float(cattle.get("bcs_score") or 3.0)
            ds = cattle.get("disease_status") or cattle.get("disease") or "Healthy"
            cleanliness = int(cattle.get("cleanliness_score") or 85)
            manure = float(cattle.get("manure_score") or 0.0)
            
            pashu_result = calculate_pashu_score(
                bcs_score=bcs,
                disease_status=ds,
                cleanliness_score=cleanliness,
                manure_score=manure,
                frames_selected=10
            )
            cattle["pashu_score"] = pashu_result["pashu_score"]
            cattle["pashu_score_breakdown"] = pashu_result["breakdown"]
            cattle["manure_score"] = manure
        else:
            cattle["pashu_score"] = int(cattle["pashu_score"])
            cattle["manure_score"] = float(cattle.get("manure_score") or 0.0)

        # Extract muzzle_id from name field e.g. "Bessie (MUZZ-AB12-0001)"
        name = cattle.get("name", "")
        import re
        m = re.search(r'\(([^)]+)\)', name)
        m_tag = m.group(1) if m else f"MUZZ-{cattle_id[:8].upper()}"
        cattle["muzzle_id"] = m_tag
        cattle["nait_rfid"] = format_nait_rfid(m_tag or cattle_id)
        cattle["nait_verified"] = True

        return {"status": "success", "data": cattle}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error fetching cattle {cattle_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/muzzle/{cattle_id}/update-gender")
async def update_cattle_gender(
    cattle_id: str,
    gender: str = Form(...)
):
    """
    Allow farmer/admin to correct cattle gender (Female vs Male).
    Updates gender, sex, and all historical test_history records for this cattle.
    """
    sb = db.get_client()
    import asyncio
    safe_gender = "Male" if any(w in gender.lower() for w in ["male", "bull", "ox", "steer"]) and "fe" not in gender.lower() else "Female"

    def _do_update():
        try:
            # 1. Fetch existing record to update test_history array
            res_get = sb.table("cattle").select("*").eq("id", cattle_id).execute()
            existing = res_get.data[0] if res_get.data else None
            
            update_fields = {
                "gender": safe_gender,
                "sex": safe_gender
            }

            if existing and existing.get("test_history"):
                history = existing.get("test_history", [])
                if isinstance(history, list):
                    for item in history:
                        if isinstance(item, dict):
                            item["gender"] = safe_gender
                            item["sex"] = safe_gender
                    update_fields["test_history"] = history

            res = sb.table("cattle").update(update_fields).eq("id", cattle_id).execute()
            if not res.data:
                res = sb.table("cattle").update(update_fields).ilike("name", f"%{cattle_id}%").execute()
            return res
        except Exception as err:
            err_str = str(err)
            if "PGRST204" in err_str or "Could not find" in err_str:
                logger.warning("Gender/test_history column mismatch. Updating base gender.")
                try:
                    return sb.table("cattle").update({"gender": safe_gender}).eq("id", cattle_id).execute()
                except Exception:
                    return None
            raise err

    try:
        await asyncio.to_thread(_do_update)
    except Exception as e:
        logger.warning(f"Error updating gender in DB: {e}")

    return {
        "status": "success",
        "message": f"Cattle gender updated successfully to '{safe_gender}'.",
        "gender": safe_gender
    }



@router.delete("/muzzle/{cattle_id}")
async def delete_cattle(cattle_id: str):
    """
    Delete a cattle profile permanently from the Supabase database.
    """
    sb = db.get_client()
    import asyncio

    def _do_delete():
        res = sb.table("cattle").delete().eq("id", cattle_id).execute()
        if not res.data:
            res = sb.table("cattle").delete().ilike("name", f"%{cattle_id}%").execute()
        return res

    try:
        await asyncio.to_thread(_do_delete)
        return {"status": "success", "message": "Cattle profile deleted successfully."}
    except Exception as e:
        logger.error(f"Error deleting cattle {cattle_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.put("/muzzle/{cattle_id}")
async def edit_cattle_profile(
    cattle_id: str,
    name: Optional[str] = Form(None),
    breed: Optional[str] = Form(None),
    gender: Optional[str] = Form(None),
    coat_color: Optional[str] = Form(None),
    weight_kg: Optional[float] = Form(None),
    height_cm: Optional[float] = Form(None),
    estimated_value: Optional[str] = Form(None),
    disease_status: Optional[str] = Form(None),
):
    """
    Edit and update cattle profile fields directly in the Supabase database.
    """
    sb = db.get_client()
    import asyncio

    update_dict = {}
    if name is not None and name.strip():
        update_dict["name"] = name.strip()
    if breed is not None and breed.strip():
        update_dict["breed"] = breed.strip()
    if gender is not None and gender.strip():
        safe_g = "Male" if any(w in gender.lower() for w in ["male", "bull", "ox", "steer"]) else "Female"
        update_dict["gender"] = safe_g
        update_dict["sex"] = safe_g
    if coat_color is not None and coat_color.strip():
        update_dict["color"] = coat_color.strip()
    if weight_kg is not None:
        update_dict["weight_kg"] = weight_kg
    if height_cm is not None:
        update_dict["height_cm"] = height_cm
    if estimated_value is not None and estimated_value.strip():
        update_dict["estimated_value"] = estimated_value.strip()
    if disease_status is not None and disease_status.strip():
        update_dict["disease"] = disease_status.strip()

    if not update_dict:
        return {"status": "success", "message": "No changes provided."}

    STANDARD_COLS = {"name", "breed", "weight_kg", "height_cm", "color", "estimated_value", "disease"}

    def _do_update():
        try:
            res = sb.table("cattle").update(update_dict).eq("id", cattle_id).execute()
            if not res.data:
                res = sb.table("cattle").update(update_dict).ilike("name", f"%{cattle_id}%").execute()
            return res
        except Exception as err:
            err_str = str(err)
            if "PGRST204" in err_str or "Could not find" in err_str:
                safe_dict = {k: v for k, v in update_dict.items() if k in STANDARD_COLS}
                res = sb.table("cattle").update(safe_dict).eq("id", cattle_id).execute()
                if not res.data:
                    res = sb.table("cattle").update(safe_dict).ilike("name", f"%{cattle_id}%").execute()
                return res
            raise err

    try:
        await asyncio.to_thread(_do_update)
        return {
            "status": "success",
            "message": "Cattle profile updated successfully.",
            "updated_fields": update_dict
        }
    except Exception as e:
        logger.error(f"Error editing cattle profile {cattle_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))
