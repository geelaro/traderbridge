"""Owner-only simulated plans, notices and fills."""

from fastapi import APIRouter, Depends, Path, Query

from api.dependencies import get_cache, local_write, owner_book
from api.schemas.sim_orders import Fill, Order, Reduction, Unmatched
from api.schemas.sim_plans import Observation, Terms
from api.services import local_actions, sim_orders, sim_plans

router = APIRouter()


@router.get("/sim-orders")
def simulated_orders(path=Depends(owner_book)):
    return sim_orders.overview(path)


@router.post("/sim-orders/preview", dependencies=local_write)
def preview_sim_order(body: Order | Fill | Reduction | Unmatched, path=Depends(owner_book), cache=Depends(get_cache)):
    return sim_orders.preview(path, cache.db_path, body)


@router.post("/sim-orders/confirm", dependencies=local_write)
def confirm_sim_order(body: local_actions.Confirmation, path=Depends(owner_book), cache=Depends(get_cache)):
    return sim_orders.confirm(path, cache.db_path, body.token)


@router.get("/sim-plans")
def simulation_history(decision_id: int = Query(ge=1), path=Depends(owner_book)):
    return sim_plans.history(path, decision_id)


@router.get("/sim-plans/notices")
def simulation_notice_feed(after: int = Query(0, ge=0, le=2**63-1),
                           through: int | None = Query(None, ge=0, le=2**63-1),
                           limit: int = Query(100, ge=1, le=500), path=Depends(owner_book)):
    return sim_plans.notice_feed(path, after, through, limit)


@router.get("/sim-plans/{plan_id}/notices")
def simulation_notices(plan_id: int = Path(ge=1, le=2**63-1),
                       after: int = Query(0, ge=0, le=2**63-1),
                       through: int | None = Query(None, ge=1, le=2**63-1), path=Depends(owner_book)):
    return sim_plans.notices(path, plan_id, after, through)


@router.post("/sim-plans/preview", dependencies=local_write)
def preview_plan(body: Terms, path=Depends(owner_book), cache=Depends(get_cache)):
    return sim_plans.preview(path, cache.db_path, body)


@router.post("/sim-plans/confirm", dependencies=local_write)
def confirm_plan(body: local_actions.Confirmation, path=Depends(owner_book), cache=Depends(get_cache)):
    return sim_plans.confirm(path, cache.db_path, body.token)


@router.post("/sim-plans/{plan_id}/check", dependencies=local_write)
def check_plan(plan_id: int, body: Observation, path=Depends(owner_book), cache=Depends(get_cache)):
    return sim_plans.check(path, cache.db_path, plan_id, body)
