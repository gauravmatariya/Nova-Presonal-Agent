import os
from pathlib import Path

def create_project_directory():
    # Get the Desktop path
    desktop_path = Path.home() / "Desktop"
    
    # Define the project directory name
    project_name = "NovaProject"
    project_dir = desktop_path / project_name
    
    # Create the directory if it doesn't exist
    if not project_dir.exists():
        project_dir.mkdir(parents=True, exist_ok=True)
        print(f"Created project directory: {project_dir}")
    else:
        print(f"Project directory already exists: {project_dir}")
    
    # Optionally create some standard subdirectories
    subdirs = ["src", "tests", "docs", "assets"]
    for subdir in subdirs:
        subdir_path = project_dir / subdir
        if not subdir_path.exists():
            subdir_path.mkdir(exist_ok=True)
            print(f"Created subdirectory: {subdir_path}")

if __name__ == "__main__":
    create_project_directory()