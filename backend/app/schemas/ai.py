"""Validated plans describe queries, never authorization or executable instructions."""
from datetime import date
from typing import Literal

import re
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Intent = Literal['conversation', 'personal_query', 'symptom_consult', 'medicine_knowledge', 'product_leaflet', 'public_knowledge', 'clarify']
ToolName = Literal['get_my_profile', 'query_my_reports', 'analyze_my_metric_trend', 'query_my_medicines', 'query_my_visits', 'search_public_knowledge', 'search_medicine_leaflet_sources', 'search_local_web']


class QueryArguments(BaseModel):
    model_config = ConfigDict(extra='forbid')
    fields: list[Literal['name', 'sex', 'age', 'height', 'weight', 'allergy', 'disease', 'family_history']] = Field(default_factory=list, max_length=9)
    metric: str = Field(default='', max_length=80)
    date_from: date | None = None
    date_to: date | None = None
    selection: Literal['latest', 'history'] = 'latest'
    last_n: int = Field(default=0, ge=0, le=20, strict=True)
    report_id: str = Field(default='', max_length=64)
    medicine_id: str = Field(default='', max_length=64)
    medicine_name: str = Field(default='', max_length=128)
    specification: str = Field(default='', max_length=128)
    manufacturer: str = Field(default='', max_length=255)
    approval_number: str = Field(default='', max_length=128)
    topic: str = Field(default='', max_length=200)
    cabinet_filter: Literal['all', 'expired', 'expiring', 'low_stock'] = 'all'
    include_personal_dose: bool = Field(default=False, strict=True)

    @field_validator('metric', 'medicine_name', 'specification', 'manufacturer', 'approval_number')
    @classmethod
    def field_not_query(cls, value):
        if re.search(r'[\r\n;；]', value):
            raise ValueError('Use a single field value, not a query or instruction')
        return value.strip()

    @field_validator('report_id', 'medicine_id')
    @classmethod
    def reference_format(cls, value):
        if value and not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', value):
            raise ValueError('Invalid selected reference')
        return value

    @model_validator(mode='after')
    def check_dates(self):
        if self.date_to and not self.date_from:
            raise ValueError('A start date is required with an end date')
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValueError('Date range is reversed')
        return self


class ToolCall(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: ToolName
    arguments: QueryArguments = Field(default_factory=QueryArguments)


class QueryPlan(BaseModel):
    model_config = ConfigDict(extra='forbid')
    intent: Intent
    calls: list[ToolCall] = Field(default_factory=list, max_length=6)
    clarification: str = Field(default='', max_length=240)


class AnswerCard(BaseModel):
    kind: Literal['fact', 'trend', 'care', 'warning', 'selection', 'status']
    title: str
    text: str
    source_ids: list[str] = Field(default_factory=list)


class FollowUpQuestion(BaseModel):
    id: str
    text: str
    choices: list[str] = Field(default_factory=list)
