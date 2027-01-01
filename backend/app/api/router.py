from fastapi import APIRouter
from app.api.routes import accounting_integration, assets, auth, catalogue_configuration, classification, controlled_inventory, controlled_inventory_compat, dashboard, dashboard_exceptions, final_assurance, guided_counts, health, location_controls, menu, modules, inventory, procurement, procurement_planning, quotation_po_workspace, receiving_workspace, recipe_costing, operations, inventory_operations, operational_integrations, pass5_operations, pass6_controls, pos_rules, pos_sync, production, production_execution, property_operations, readiness, shared_master_data, stabilization, stock_ledger, supplier_360, staff_identity_integration, staff_meals
from app.api.routes import recipe_library, prep_planning
api_router = APIRouter()
api_router.include_router(recipe_library.router)
api_router.include_router(prep_planning.router)
from app.api.routes import users
from app.api.routes import material_graph
api_router.include_router(material_graph.router)
api_router.include_router(users.router)
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(dashboard.router)
api_router.include_router(dashboard_exceptions.router)
api_router.include_router(guided_counts.router)
api_router.include_router(inventory.router)
api_router.include_router(menu.router)
api_router.include_router(staff_meals.router)
api_router.include_router(classification.router)
api_router.include_router(stock_ledger.router)
api_router.include_router(supplier_360.router)
api_router.include_router(procurement_planning.router)
api_router.include_router(quotation_po_workspace.router)
api_router.include_router(receiving_workspace.router)
api_router.include_router(recipe_costing.router)
api_router.include_router(procurement.router)
api_router.include_router(catalogue_configuration.router)
api_router.include_router(location_controls.router)
api_router.include_router(operations.router)
api_router.include_router(controlled_inventory_compat.router)
api_router.include_router(controlled_inventory.router)
api_router.include_router(inventory_operations.router)
api_router.include_router(property_operations.router)
api_router.include_router(assets.router)
api_router.include_router(pass5_operations.router)
api_router.include_router(pass6_controls.router)
api_router.include_router(production.router)
api_router.include_router(production_execution.router)
api_router.include_router(pos_rules.router)
api_router.include_router(pos_sync.router)
api_router.include_router(shared_master_data.router)
api_router.include_router(accounting_integration.router)
api_router.include_router(operational_integrations.router)
api_router.include_router(staff_identity_integration.router)
api_router.include_router(final_assurance.router)
api_router.include_router(readiness.router)
api_router.include_router(stabilization.router)
api_router.include_router(modules.router)

from app.api.routes import tutorials
api_router.include_router(tutorials.router)
from app.api.routes import expected_delivery
api_router.include_router(expected_delivery.router)

from app.api.routes import room_usage
api_router.include_router(room_usage.router)

from app.api.routes import purchase_review_controls
api_router.include_router(purchase_review_controls.router)

from app.api.routes import ops_stock_requests
api_router.include_router(ops_stock_requests.router)

from app.api.routes import stock_request_resume
api_router.include_router(stock_request_resume.router)
