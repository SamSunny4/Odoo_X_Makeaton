import re

from django.core.exceptions import BadRequest
from django.core.files.uploadhandler import MemoryFileUploadHandler


class RejectUploads(MemoryFileUploadHandler):
    """Allow one bounded in-memory proof only on the private enrolment route."""

    def new_file(self, *args, **kwargs):
        if (not re.fullmatch(r"/academy/files/[0-9]+/", self.request.path_info)
                or not self.request.user.is_authenticated or not self.activated
                or getattr(self, "accepted", False)):
            raise BadRequest("File uploads are disabled.")
        self.accepted = True
        super().new_file(*args, **kwargs)

    def receive_data_chunk(self, raw_data, start):
        if start + len(raw_data) > 2_000_000:
            raise BadRequest("File too large.")
        return super().receive_data_chunk(raw_data, start)
