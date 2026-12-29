from django.core.paginator import Paginator


def paginate(request, queryset, key="page"):
    """Giữ bộ lọc và trang của bảng còn lại, kể cả khi nhiều dòng trùng ngày."""
    ordering = queryset.query.order_by or queryset.model._meta.ordering
    paginator = Paginator(queryset.order_by(*ordering, "-pk"), 25)
    page = paginator.get_page(request.GET.get(key))
    params = request.GET.copy()

    def link(number):
        params[key] = number
        return "?" + params.urlencode()

    page.links = [
        (number, link(number) if number != paginator.ELLIPSIS else None)
        for number in paginator.get_elided_page_range(page.number, on_each_side=1, on_ends=1)
    ]
    return page
