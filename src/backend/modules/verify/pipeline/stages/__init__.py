"""Pipeline stages (v2). Each stage is a crash-contained evidence producer."""

from .base import CANONICAL_STAGE_ORDER, Stage, safe_run
from .classification import DocClassificationStage
from .consistency import AcademicLogicStage, InternalConsistencyStage
from .crossdoc import CrossDocumentIdentityStage
from .fields import FieldExtractionStage
from .forensics import MetadataAnalysisStage, VisualForensicsStage
from .identify import IdentificationStage
from .inspect_file import FileInspectionStage
from .layout import LayoutAnalysisStage
from .ocr import OcrStage
from .qr import QrBarcodeStage
from .semantic import SemanticAssistStage
from .signatures import DigitalSignatureStage, SyntheticContentStage
from .issuer import IssuerVerificationStage

__all__ = [
    "CANONICAL_STAGE_ORDER",
    "Stage",
    "safe_run",
    "DocClassificationStage",
    "FileInspectionStage",
    "LayoutAnalysisStage",
    "IdentificationStage",
    "OcrStage",
    "FieldExtractionStage",
    "InternalConsistencyStage",
    "CrossDocumentIdentityStage",
    "AcademicLogicStage",
    "VisualForensicsStage",
    "MetadataAnalysisStage",
    "QrBarcodeStage",
    "DigitalSignatureStage",
    "SyntheticContentStage",
    "IssuerVerificationStage",
    "SemanticAssistStage",
]
