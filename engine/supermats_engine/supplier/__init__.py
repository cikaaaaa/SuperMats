"""Supplier import: material pictures from product pages, PDF catalogues
and screenshots, with the name, code and size when the source shows them."""


class SupplierError(ValueError):
    """A page, file or picture could not be read; the message is for the user."""
