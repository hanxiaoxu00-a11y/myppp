"""同步微博和小红书六个集合。默认只校验，--embed 才会补录。"""
from backend.pipeline.social import main


if __name__ == "__main__":
    main()
