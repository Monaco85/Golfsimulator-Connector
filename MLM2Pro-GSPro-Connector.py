import sys

from src import webcam_putting

if __name__ == '__main__':
    if len(sys.argv) > 2 and sys.argv[1] == webcam_putting.ARGUMENT:
        webcam_putting.run(sys.argv[2:])
    else:
        from src.main import main
        main()
