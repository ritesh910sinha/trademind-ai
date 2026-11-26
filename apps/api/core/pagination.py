from rest_framework.pagination import CursorPagination


class DefaultCursorPagination(CursorPagination):
    """Cursor pagination (ARCHITECTURE.md §6). Subclasses set a stable, unique ordering."""

    page_size = 100
    max_page_size = 500
    page_size_query_param = "page_size"
