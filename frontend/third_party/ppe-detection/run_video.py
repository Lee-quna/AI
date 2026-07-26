from pathlib import Path
from detect import detect_video

# Configuration
VIDEO_PATH = "test_videos\ppe-2.mp4"
OUTPUT_NAME = "output_video.mp4"


def process_video(video_path: str, output_name: str = "output_video.mp4"):
    """
    Process a video with PPE detection and save the result.
    
    Args:
        video_path: Path to input video file
        output_name: Name for output video file
    """
    video_path = Path(video_path)
    
    # Check if video exists
    if not video_path.exists():
        print(f"❌ Video not found: {video_path}")
        return
    
    print(f"📹 Processing video: {video_path.name}")
    print(f"   Output will be saved as: {output_name}")
    
    try:
        output_path = detect_video(str(video_path), output_name)
        print(f"\n✅ Video processing complete!")
        print(f"   Result saved to: {output_path}")
    except Exception as e:
        print(f"\n❌ Error during processing: {str(e)}")


if __name__ == "__main__":
    process_video(VIDEO_PATH, OUTPUT_NAME)