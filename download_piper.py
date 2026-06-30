"""
download_piper.py
=================
Downloads the Rhasspy Piper offline TTS Windows binary and the en_US-lessac-medium model.
Stores them directly into the data/piper/ directory.
"""

import os
import zipfile
import urllib.request
import logging

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("PiperDownloader")

PIPER_ZIP_URL = "https://github.com/rhasspy/piper/releases/download/2023.11.14-2/piper_windows_amd64.zip"
VOICE_ONNX_URL = "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/en/en_US/lessac/medium/en_US-lessac-medium.onnx"
VOICE_JSON_URL = "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/en/en_US/lessac/medium/en_US-lessac-medium.onnx.json"

TARGET_DIR = os.path.join("data", "piper")
ZIP_PATH = os.path.join(TARGET_DIR, "piper.zip")

def download_file(url, target_path):
    logger.info(f"Downloading {url} to {target_path}...")
    try:
        # Simple progress report callback
        def reporthook(blocknum, blocksize, totalsize):
            readsofar = blocknum * blocksize
            if totalsize > 0:
                percent = readsofar * 1e2 / totalsize
                s = f"\rProgress: {percent:.1f}% ({readsofar}/{totalsize} bytes)"
                print(s, end="")
            else:
                print(f"\rRead: {readsofar} bytes", end="")
        
        urllib.request.urlretrieve(url, target_path, reporthook)
        print("\nDownload complete.")
    except Exception as e:
        logger.error(f"Failed to download {url}: {e}")
        raise e

def main():
    os.makedirs(TARGET_DIR, exist_ok=True)
    
    # 1. Download Piper Binary Zip
    if not os.path.exists(os.path.join(TARGET_DIR, "piper.exe")):
        logger.info("Piper binary not found. Downloading...")
        download_file(PIPER_ZIP_URL, ZIP_PATH)
        
        logger.info("Extracting Piper zip file...")
        try:
            with zipfile.ZipFile(ZIP_PATH, 'r') as zip_ref:
                # The zip contains a folder 'piper' containing the files. 
                # We extract everything to a temporary extraction folder, then move files to data/piper/
                temp_extract = os.path.join(TARGET_DIR, "temp_extract")
                zip_ref.extractall(temp_extract)
                
                # Move files from temp_extract/piper/* to data/piper/
                source_dir = os.path.join(temp_extract, "piper")
                if os.path.exists(source_dir):
                    for file_name in os.listdir(source_dir):
                        src = os.path.join(source_dir, file_name)
                        dst = os.path.join(TARGET_DIR, file_name)
                        if os.path.exists(dst):
                            os.remove(dst)
                        os.rename(src, dst)
                    
                    # Clean up temp extraction folder
                    import shutil
                    shutil.rmtree(temp_extract)
            
            logger.info("Extraction complete.")
        except Exception as e:
            logger.error(f"Extraction failed: {e}")
        finally:
            if os.path.exists(ZIP_PATH):
                os.remove(ZIP_PATH)
    else:
        logger.info("Piper binary already exists. Skipping download.")

    # 2. Download ONNX Model
    model_path = os.path.join(TARGET_DIR, "en_US-lessac-medium.onnx")
    if not os.path.exists(model_path):
        logger.info("Voice ONNX model not found. Downloading...")
        download_file(VOICE_ONNX_URL, model_path)
    else:
        logger.info("Voice ONNX model already exists. Skipping download.")

    # 3. Download JSON Config
    json_path = os.path.join(TARGET_DIR, "en_US-lessac-medium.onnx.json")
    if not os.path.exists(json_path):
        logger.info("Voice configuration JSON not found. Downloading...")
        download_file(VOICE_JSON_URL, json_path)
    else:
        logger.info("Voice configuration JSON already exists. Skipping download.")

    logger.info("Piper and Voice model check complete.")

if __name__ == "__main__":
    main()
