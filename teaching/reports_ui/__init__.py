"""Isolated mock contract for the K0 report pages (3B-3-UI-01).

The real report engine belongs to the business lane. This package only serves
the frozen mock JSON so the pages can be built and reviewed before it lands.
Nothing here is mounted by ``platform_config.urls``; the isolated URLConf
``teaching.reports_ui_urls`` is used instead.
"""
