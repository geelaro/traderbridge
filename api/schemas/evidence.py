"""A single claim has one epistemic category. Commentary stays separate."""
from datetime import date
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from api.schemas.briefings import Slot

RecordId = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
Note = Annotated[str, Field(max_length=2000)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Citation(Strict):
    day: date
    slot: Slot
    version: int = Field(ge=1)


class Observation(Strict):
    event_key: str = Field(min_length=1, max_length=100)
    edition: int = Field(default=1, ge=1, le=100000)


class Macro(Observation):
    kind: Literal["macro"]
    release_at: AwareDatetime
    phase: Literal["consensus", "initial", "revision", "reaction"]

    @model_validator(mode="after")
    def initial_once(self):
        if self.phase == "initial" and self.edition != 1:
            raise ValueError("初值只有一期，后续发布请选择修订值")
        return self


class Industry(Observation):
    kind: Literal["industry"]
    sector: Literal["AI", "设备", "DRAM", "NAND", "HDD"]
    driver: Literal["供需", "库存", "价格", "资本开支", "技术"]
    direction: Literal["上升", "持平", "下降", "分化", "待核实"]


class Company(Observation):
    kind: Literal["company"]
    section: Literal["thesis", "forecast", "earnings", "filing", "guidance", "valuation"]
    currency: Literal["USD"] = "USD"
    basis: Literal["GAAP", "adjusted"] | None = None
    value: str | None = Field(None, pattern=r"^-?[0-9]{1,12}(\.[0-9]{1,6})?$")

    @model_validator(mode="after")
    def check_metric(self):
        from decimal import Decimal
        numeric = self.section in ("forecast", "earnings", "valuation")
        if numeric != (self.value is not None) or numeric != (self.basis is not None):
            raise ValueError("共识、财报和估值必须填写数值及口径，其他栏目请留空")
        if self.section == "valuation" and Decimal(self.value) <= 0:
            raise ValueError("市盈率必须为正")
        return self


class Claim(Strict):
    observation: Macro | Industry | Company | None = Field(default=None, discriminator="kind")
    asset_id: str = Field(min_length=1, max_length=80)
    category: Literal["fact", "consensus", "inference", "judgment"]
    statement: str = Field(min_length=1, max_length=4000)
    source: str = Field(min_length=1, max_length=500)
    event_at: AwareDatetime
    published_at: AwareDatetime
    acquired_at: AwareDatetime
    status: Literal["current", "delayed", "historical", "missing"]
    reliability: Literal["high", "medium", "low", "unverified"]
    rationale: str = Field(min_length=1, max_length=1000)
    bull: Note = ""
    bear: Note = ""
    bias: Note = ""
    assumption: Note = ""
    invalidation: Note = ""
    review_day: date | None = None
    briefing: Citation | None = None
    reason: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def validate_times(self):
        if self.published_at > self.acquired_at or self.event_at > self.acquired_at:
            raise ValueError("事件和发布时间不得晚于获取时间")
        obs = self.observation
        if isinstance(obs, Macro):
            if not self.asset_id.startswith("macro:"):
                raise ValueError("宏观记录请选择全球、美国或中国宏观")
            if obs.phase == "consensus":
                if self.category != "consensus" or self.acquired_at >= obs.release_at:
                    raise ValueError("共识须在首次发布前获取并归入市场共识")
            elif (self.category != "fact" or self.published_at < obs.release_at
                  or self.event_at < obs.release_at):
                raise ValueError("发布结果或反应须为首次发布后的事实")
            elif obs.phase == "initial" and self.published_at != obs.release_at:
                raise ValueError("初值的发布时间应与首次发布时间一致")
            elif obs.phase == "revision" and self.published_at <= obs.release_at:
                raise ValueError("修订值必须晚于首次发布")
        elif self.asset_id.startswith("macro:"):
            raise ValueError("宏观对象需要填写发布阶段和首次发布时间")
        if isinstance(obs, Company):
            category = {"forecast": "consensus", "thesis": "judgment"}.get(obs.section, "fact")
            if self.category != category or self.event_at > self.published_at:
                raise ValueError("请核对公司资料分类，观测时间不得晚于发布")
        if isinstance(obs, Industry) and self.category != "fact":
            raise ValueError("行业变化须关联客观事实")
        return self


class Proposal(Strict):
    id: RecordId | None = None
    previous: int = Field(default=0, ge=0)
    item: Claim

    @model_validator(mode="after")
    def check_revision(self):
        if bool(self.id) != bool(self.previous) or (self.id and not self.item.reason):
            raise ValueError("修订需要记录编号、原版本和修订原因")
        return self


class Revision(Claim):
    id: RecordId
    version: int
    recorded_at: AwareDatetime


class EvidenceBoard(BaseModel):
    cutoff: AwareDatetime
    can_edit: bool
    assets: dict[str, str]
    rows: list[Revision]


class Preview(BaseModel):
    token: str
    item: Claim
    version: int


class Saved(BaseModel):
    id: RecordId
    version: int
    recorded_at: AwareDatetime
