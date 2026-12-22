# EU5 Shared Knowledge Brief

> Generated from this base checkout. Do not edit directly.
> Last updated: 2026-12-20

## Startup

- Read this base's `CLAUDE.md` plus the project workspace's `CLAUDE.md`.
- Read this brief and the workspace's own `docs/knowledge/BRIEF.md`.
- Consult `.eu5-base/reference_official_defines/`, `.eu5-base/reference_game_files/`, and the workspace-appropriate community snapshot.
- For GUI work, read `.eu5-base/docs/guides/EU5_GUI_Modding_Guide.md`; the renderer accepts explicit workspace and game paths.

## Live EU5 Verification Policy (MANDATORY)

- **Default:** Do NOT launch `eu5.exe` / EU5 for live in-game verification; the user performs in-game verification themselves.
- **Exception:** Only when the user explicitly requests strong/full automated execution (e.g., “强自动化执行任务”), the agent **should** launch `eu5.exe` for live verification using an isolated `-userdir` inside a disposable workspace `tmp/` directory.

## Secrets & credentials (MANDATORY)

- NEVER ask for, print, echo, slice, or dump `STEAM_WEB_API_KEY`, `$env:*`, `Env:`, `os.environ`, or `HKCU\Environment` (emit at most a boolean when checking readiness).
- Never pass `--key` / `--api-key` CLI flags or run `curl -v` / ad-hoc `?key=` commands; scrub raw/URL-encoded secrets + `key=` params and re-raise errors with `from None`. Read `.eu5-base/docs/knowledge/risk_cards/secrets_and_workshop_api.md`.

## Shared resources

- `reference_game_files/`: one filtered 1.4 text mirror; source snapshots/logs are recorded in `migration/`.
- `reference_official_defines/`: official type and script definitions.
- `reference_mods/`: shared community reference collection; installed Workshop refresh provenance is recorded in `migration/`.
- `vanilla_error_filters.txt`: additive union of both vanilla log baselines; exact sources and rule origins are under `migration/`.

## Shared enums

| Enum | Values | Source |
| --- | --- | --- |
| `location_rank` | rural_settlement, town, city, megalopolis | reference_game_files/game/in_game/common/location_ranks/00_default.txt |
| `government_type` | monarchy, republic, theocracy, tribe, steppe_horde | reference_game_files/game/in_game/common/government_types/00_default.txt |

## Shared tools

- `scripts/export_event_review_site.py`: build an offline catalogue from EU5 scripts or YAML/JSON design drafts and collect Markdown feedback. See `docs/guides/Event_Review_Site.md` and `scripts/test_event_review_site.py`.
- `scripts/workshop_manager.py`: full Steam Workshop manager (`validate`, `status`, `pull`, `diff`, `update`) combining Web API multilingual inspection/readback with granular `steam_api64.dll` updates (description-only, title-only, tags-only, thumbnail, visibility, content) and `7999`-byte / BBCode checks. See `docs/guides/Workshop_Manager.md` and `docs/knowledge/risk_cards/secrets_and_workshop_api.md`.
- `scripts/test_workshop_manager.py`: offline regressions for payload validation, BBCode checks, CRLF/LF diffing, `--check`/`--apply` guards, per-setter DLL isolation, and secret redaction.
- `scripts/fetch_workshop_item.py`: read-only Steam Workshop item fetcher (raw BBCode `file_description`, title, tags, UTF-8 byte count vs 8000-byte UGC limit); supports `--lang` via `STEAM_WEB_API_KEY` (`IPublishedFileService/GetDetails/v1`, process env then Windows `HKCU\Environment`) with unauthenticated English fallback and secret redaction. See `docs/guides/Workshop_Item_Fetch.md` and `docs/knowledge/risk_cards/secrets_and_workshop_api.md`.
- `scripts/test_fetch_workshop_item.py`: offline regressions for language mapping, API key lookup, secret redaction in HTTP/URL errors, `--out`/`--json`/`--description-only` output, and English fallback.
- `scripts/update_workshop_tags.py`: synchronize an existing EU5 Workshop item's tags from explicit `--metadata` and `--item-id`; offline preview by default, `--check` reads Steam, `--apply` submits tags and verifies the result. See `docs/guides/Workshop_Tags.md`.
- `scripts/test_update_workshop_tags.py`: offline regressions for input validation, tag-only submission, callback handling and shared-path resolution.

## Shared anti-patterns

The shared registry contains **372** reusable rules. Load the workspace registry cumulatively; do not shadow a shared ID.

| ID | Category | Scope |
| --- | --- | --- |
| `action_button_diamond_datacontext_breaks_tooltip` | gui | any |
| `add_country_modifier_auto_modifier_id` | modifier | country |
| `add_treasury_nonexistent` | script | country |
| `advance_inject_duplicates_allow_block` | modifier | any |
| `artist_selector_should_use_artist_column` | gui | character |
| `artist_skill_is_normalized_float` | modifier | character |
| `artist_skill_modifier_invalid` | modifier | character |
| `auto_modifier_missing_name_localization` | localization | modifier |
| `background_widget_expanding_width_distorts_fixed_aspect_illustration` | gui | any |
| `blockoverride_content_indirectly_inside_vbox_via_base_template` | gui | any |
| `blockoverride_widget_child_invalid` | gui | any |
| `boolean_modifier_can_recruit_regiment_numeric` | modifier | location |
| `broad_location_iterator_uses_direct_nullable_links` | scope | location |
| `building_efficiency_colon_chain_numeric_read_invalid` | script | any |
| `building_efficiency_not_input_goods_access` | script | any |
| `building_eu4_price_numeric` | modifier | location |
| `building_level_not_current_employment` | script | building |
| `building_upgrade_completion_relying_on_on_built` | script | building |
| `change_variable_add_prev_var` | script | any |
| `change_variable_divide_is_integer` | script | any |
| `change_variable_uses_value_key` | script | any |
| `change_variable_value_op_invalid` | scripted_values | any |
| `character_interaction_recipient_requires_select_trigger` | scope | character |
| `character_modifier_country_cabinet_efficiency` | modifier | character |
| `character_modifier_missing_game_data_category` | modifier | character |
| `character_traits_wrong_directory` | script | any |
| `cmf_log_entry_overloaded` | framework | any |
| `cmf_suppress_for_confirmed_dynamic_reference_variables` | workflow | any |
| `cmf_suppress_status_is_not_proof_a_variable_reference_is_real` | effect | any |
| `cmf_warning_suppression_established_mechanism_for_dynamic_reference_variables` | workflow | any |
| `cmm_compat_opt_in_reuses_legacy_setting_id` | framework | country |
| `cmm_default_off_alias_initialized` | framework | global |
| `cmm_disabled_setting_left_registered` | framework | country |
| `commented_scripted_list_iterator_not_registered` | scope | country |
| `comparison_plain_var_numeric_rhs_in_iterator` | script | any |
| `comparison_prev_var_numeric_rhs` | script | any |
| `compatibility_authority_stale_after_vanilla_patch` | modifier | any |
| `conditional_estate_enablement_misattributed_to_country_setup` | scope | pop |
| `console_effect_and_debug_log_values` | scope | location |
| `construct_building_cost_multiplier_needs_reason` | script | location |
| `cost_modifier_renamed_to_efficiency_1_3` | modifier | any |
| `country_capital_link_non_optional_in_trigger` | scope | country |
| `country_interaction_accept_unset_selection_reads` | scope | country |
| `country_interaction_potential_io_iterator_without_actor` | scope | country |
| `country_trigger_root_inside_situation_every_country` | scope | country |
| `create_art_dynamic_event_missing_type_key` | script | location |
| `create_io_inner_effects_must_be_hidden` | script | any |
| `custom_build_action_without_explicit_cap` | script | building |
| `custom_description_collapses_multi_condition_tooltip` | gui | scripted_triggers |
| `custom_description_effect_needs_effect_loc` | localization | any |
| `custom_description_needs_trigger_loc` | localization | any |
| `custom_goods_missing_modifier_type_family` | modifier | country |
| `custom_goods_reuses_vanilla_goods_color` | script | any |
| `custom_localization_call_needs_typed_scope_link_not_bare_root` | localization | any |
| `custom_modifier_type_missing_modifier_icon` | modifier | any |
| `custom_tooltip_do_not_remove` | gui | any |
| `custom_tooltip_unguarded_comparison_corrupts_later_effect_tooltip_in_same_pass` | gui | any |
| `customizable_localization_duplicate_key_ignored` | localization | character |
| `database_operation_priority_ignored` | compatibility | top-level database object |
| `deferred_reward_via_trigger_event_silently_invisible_to_tooltip_preview` | events | any |
| `demands_goods_by_pops_is_shortage_not_consumption` | trigger | market |
| `derived_cache_variable_not_recomputed_after_restoring_its_source_counters` | effect | any |
| `destroy_building_forcefully_in_button_effect_chain_fails_tooltip_preview_even_with_owner_link` | gui | any |
| `destroy_building_forcefully_needs_hidden_effect_even_inside_deferred_event_option` | events | any |
| `destroy_building_target_via_custom_saved_scope_breaks_tooltip_preview` | gui | any |
| `dynamic_scope_value_must_use_script_value_block` | script | any |
| `effect_conditional_chain_inside_scripted_trigger` | script | any |
| `effect_localization_positive_negative_share_loc_key` | localization | any |
| `effect_localization_third_country_context_missing` | localization | any |
| `effect_scalar_vocabulary_missing_target_check` | event | country |
| `engineering_building_loc_used_as_game_concept` | localization | gui |
| `estate_building_count_hardcoded_lists` | scope | location |
| `eu4_has_province_modifier` | scope | location |
| `eu4_province_modifier_scope` | scope | location/country |
| `eu5_14_country_modifier_name_field` | modifier | country |
| `eu5_1_2_cost_modifier_compatibility` | modifier | any |
| `eu5_has_no_ck2_style_global_flag_use_global_variable` | effect | any |
| `eu5_vanilla_copy_singleton_file_cannot_split_across_mods` | localization | any |
| `europedia_custom_scrollbox_missing_size_contract` | gui | any |
| `europedia_page_has_no_native_registration` | gui | any |
| `event_building_cost_manual_text_hidden_construction` | event | building |
| `event_flavor_invalid_key` | event | any |
| `event_gui_structure_downgrade_for_data_change` | event | any |
| `event_id_multi_dot` | event | any |
| `event_loc_root_makescope_getvariable` | localization | any |
| `event_missing_outcome_field` | event | any |
| `event_multiple_desc_blocks_invalid` | event | any |
| `event_numeric_id_over_9999` | event | any |
| `event_option_computed_variable_map_key_for_dynamic_building_tooltip` | event | variable_map |
| `event_option_effect_reads_newly_set_variable` | event | country |
| `event_option_hidden_effect_not_performance_boundary` | event | any |
| `event_option_name_needs_customizable_localization_not_dynamic_dispatch` | event | any |
| `event_option_temp_variable_used_by_visible_helper` | event | any |
| `expanding_row_wrapper_vbox_missing_layoutpolicy_horizontal` | gui | any |
| `flat_gold_cost_when_dynamic_event_cost_intended` | script | country |
| `float_precision_exceeds_5dp` | precision | any |
| `game_concept_loc_without_concept_definition` | localization | game_concepts |
| `game_is_initialized_delays_situation_spawn` | script | any |
| `generated_static_modifier_key_flood_hash_collision_risk` | localization | global |
| `generic_action_ai_list_io_leader_country_this` | scope | country |
| `generic_action_allow_rechecks_select_target_availability` | performance | generic_actions |
| `generic_action_character_type_is_unsupported` | enum | character |
| `generic_action_cleanup_effect_must_be_hidden` | script | any |
| `generic_action_confirmation_needs_pending_variable_overlay_not_engine_window` | gui | any |
| `generic_action_helper_assumes_root_owner` | scope | generic_actions |
| `generic_action_hidden_effect_not_hover_boundary` | script | any |
| `generic_action_loc_uses_gui_country_binding` | localization | generic_actions |
| `generic_action_missing_ai_list` | script | country |
| `generic_action_missing_message_type` | script | country |
| `generic_action_nullable_numeric_comparison_direct` | scope | generic_actions |
| `generic_action_player_selector_uses_ai_interaction_source_list` | generic_actions | any |
| `generic_action_scripted_trigger_assumes_root_owner` | scope | generic_actions |
| `generic_action_selector_unknown_attribute_column` | generic_actions | character |
| `generic_action_single_right_click_uses_right_action` | gui | any |
| `global_var_unguarded_in_script_value` | scope | global |
| `global_variable_map_add_does_not_update` | scope | global |
| `goods_demand_block_value_syntax` | scripted_values | pop |
| `government_trigger_eu4_style` | enum | country |
| `govhouse_tactic_as_character_modifier` | modifier | country |
| `gui_action_button_ui_action_enabled_out_of_context` | gui | generic_actions |
| `gui_anchor_invalid_concatenated_token` | gui | any |
| `gui_bare_widget_never_sizes_to_its_children` | gui | any |
| `gui_blockoverride_cannot_parameterize_siblings` | gui | any |
| `gui_boolean_helper_arity` | gui | any |
| `gui_button_missing_tooltip` | gui | any |
| `gui_compatibility_merge_uses_stale_upstream_base` | compatibility | gui |
| `gui_conditional_background_image_needs_explicit_size` | gui | any |
| `gui_country_action_parameter_uses_self` | gui | generic_actions |
| `gui_css_like_fittype_contain` | gui | image |
| `gui_datamodel_getlist_scope_wrapper` | gui | any |
| `gui_datamodel_item_multiple_children` | gui | any |
| `gui_dim_copy_over_opaque_icon` | gui | any |
| `gui_duplicate_sibling_row_names` | gui | any |
| `gui_dynamic_composite_key_variable_map_lookup` | gui | any |
| `gui_dynamic_selectgameconcept_localized_key` | gui | localization |
| `gui_dynamicgridbox_ignores_horizontal_wrap` | gui | any |
| `gui_effect_preview_replaced_with_manual_text` | gui | any |
| `gui_equality_comparison_cfixedpoint` | gui | any |
| `gui_expression_properties_need_brackets` | gui | any |
| `gui_fixed_card_header_needs_explicit_width` | gui | any |
| `gui_fixedpoint_conversion_requires_fixedpoint_arithmetic` | gui | any |
| `gui_flowcontainer_does_not_wrap_by_width` | gui | any |
| `gui_format_tag_requires_separator_before_punctuation` | gui | any |
| `gui_fractional_stretch_weights_collapse` | gui | any |
| `gui_generated_block_shape_change_requires_rebuild_not_line_patch` | gui | any |
| `gui_generator_function_missing_final_closing_brace_cascades_nesting` | gui | any |
| `gui_getflagname_used_as_raw_key` | gui | variable_map |
| `gui_getvariable_getgoods_invalid` | gui | any |
| `gui_getvariable_getinternationalorganization_invalid` | gui | international_organization |
| `gui_goods_icon_missing_from_font_icons` | gui | any |
| `gui_goodsview_inaccessible_in_tooltip` | gui | any |
| `gui_guessing_type_blocks` | gui | any |
| `gui_hbox_assumed_left_aligned` | gui | any |
| `gui_hbox_unbounded_multiline_text_width` | gui | any |
| `gui_texticon_inside_large_header_font_text` | gui | any |
| `gui_icon_percent_position_ignored` | gui | any |
| `gui_ignoreinvisible_on_plain_widget` | gui | any |
| `gui_io_member_row_leader_check_wrong_shape` | gui | international_organization |
| `gui_io_membertype_name_filter_empty` | gui | international_organization |
| `gui_legacy_header_action_copied_into_1_4` | gui | any |
| `gui_list_filter_needs_cached_variable` | gui | country |
| `gui_location_tooltip_effect_location_owner_link` | gui | location |
| `gui_market_getlocation_invalid` | gui | any |
| `gui_migration_rejects_current_upstream_snapshot` | gui | any |
| `gui_modify_texture_requires_rendered_layer` | gui | texture |
| `gui_no_get_area_accessor` | gui | any |
| `gui_no_getgoods_from_string` | gui | any |
| `gui_node_graph_connectors_need_prebaked_overlay` | gui | any |
| `gui_numeric_constant_is_not_a_binding` | gui | any |
| `gui_numeric_property_cannot_use_text_formatting` | gui | any |
| `gui_old_road_builder_function_in_1_4` | gui | any |
| `gui_only_global_variable_map_unused_warning` | gui | global |
| `gui_only_scope_variable_unused_warning` | gui | any |
| `gui_override_requires_an_existing_slot` | gui | any |
| `gui_pieslice_colour_is_rgb_and_values_are_raw_counts` | gui | any |
| `gui_plus_number_format_prints_sign` | gui | any |
| `gui_progressbar_margin_top` | gui | any |
| `gui_progressbar_needs_an_empty_texture` | gui | any |
| `gui_progressbar_using_is_a_type_not_a_texture` | gui | any |
| `gui_prototype_mock_default_masks_missing_data` | gui | any |
| `gui_quoted_string_newline_escape` | gui | any |
| `gui_raw_text_localization_substitution_literal` | gui | any |
| `gui_removed_global_input_instance_property` | gui | any |
| `gui_renderer_flattens_nested_datacontext` | gui | any |
| `gui_requirements_list_empty_block_title_override` | gui | any |
| `gui_select_location_to_build_string` | gui | building |
| `gui_show_modifier_effect_dynamic_key_static_reference` | gui | modifier |
| `gui_show_trigger_conditions_dynamic_key_needs_numeric_id_alias` | gui | trigger |
| `gui_sibling_overlay_outside_datacontext_scope_loses_context` | gui | country |
| `gui_situation_get_player_country_nonexistent` | gui | any |
| `gui_slider_template_background_dropped` | gui | any |
| `gui_spriteborder_framesize_in_texture_pixels` | gui | any |
| `gui_stacked_bar_is_barchart_not_progressbar_arithmetic` | gui | any |
| `gui_state_on_start_does_not_inherit_datacontext` | gui | any |
| `gui_text_localizes_raw_text_is_literal` | gui | any |
| `gui_text_missing_localization_key` | localization | any |
| `gui_text_single_autoresize_beats_declared_size` | gui | any |
| `gui_texture_concatenate_raw_path` | gui | texture |
| `gui_tooltip_fixed_height_row_overflows` | gui | any |
| `gui_tooltip_listbase_already_emits_a_table_header` | gui | any |
| `gui_tooltip_text_block_ignores_row_size_override` | gui | sizing |
| `gui_tooltip_text_block_outside_tooltip_context` | gui | any |
| `gui_tooltip_text_template_requires_context` | gui | any |
| `gui_variable_comparison_no_operators` | gui | any |
| `gui_variable_isset_check` | gui | any |
| `gui_visibility_gate_on_proxy_variable_not_the_real_condition` | gui | any |
| `gui_wrapping_text_without_max_width_inflates_frame` | gui | any |
| `has_building_is_not_completion_gate` | script | building |
| `hbox_explicit_size_without_layoutpolicy_horizontal_collapses_to_content_width` | gui | any |
| `hidden_event_missing_title` | event | events |
| `icon_widget_before_texticon_check` | gui | any |
| `inject_duplicate_nested_trigger_section` | compatibility | top-level database object |
| `io_any_member_of_not_effect_iterator` | scope | country |
| `io_character_card_sort_highlight_without_filtered_list` | gui | any |
| `io_custom_tab_scrollarea_autosize_wrapper_misaligns` | gui | any |
| `io_has_leader_invalid_gui_function` | gui | any |
| `io_header_controls_in_country_header_extra` | gui | international_organization |
| `io_idle_parliament_issue_nonpositive_wants_bias` | script | international_organization |
| `io_law_category_missing_uppercase_loc` | localization | international_organization |
| `io_law_vote_without_parliament_location` | script | international_organization |
| `io_law_vote_without_special_status_power` | script | international_organization |
| `io_limit_leader_country_non_optional` | scope | any |
| `io_link_invalid_same_tick_creation` | scope | any |
| `io_monthly_change_signed_contribution_inside_named_add` | script | international_organization |
| `io_non_unique_scope_link` | scope | any |
| `io_parliament_issue_without_special_status_agenda` | script | international_organization |
| `io_policy_activation_direct_leader_country` | scope | international_organization |
| `io_policy_ai_math_scope_recipient_requires_exists` | scope | international_organization |
| `io_policy_execution_scope_recipient_unset` | scope | international_organization |
| `io_policy_leader_country_modifier_unguarded_recipient_tooltip` | script | international_organization |
| `io_policy_member_modifier_utility_unfiltered` | script | international_organization |
| `io_scoped_effect_called_inside_create_io_block` | scope | international_organization |
| `io_single_member_parliament_without_leader_special_status` | script | international_organization |
| `io_special_status_auto_bestow_without_lifecycle_sync` | script | international_organization |
| `io_special_status_missing_parliament_modifier_types` | modifier | international_organization |
| `io_trigger_iterator_limit_invalid` | scope | country |
| `io_typed_variable_update_in_on_action` | script | any |
| `is_courtier_invalid_after_move_country_unilateral` | scope | character |
| `kill_character_yes_in_character_scope` | event | character |
| `limit_in_scope_transition_block` | scope | any |
| `loc_color_tag_adjacent_text` | localization | any |
| `loc_color_tag_adjacent_variable` | localization | any |
| `loc_text_format_tag_catalog_undiscovered` | localization | any |
| `local_var_lost_across_var_scope_switch` | scope | any |
| `local_variables_are_not_market_storage` | scope | any |
| `localization_duplicate_key_across_files` | localization | any |
| `localization_generated_caption_has_one_owner` | localization | any |
| `localization_getbuilding_function_invalid` | localization | building |
| `localization_value_raw_physical_newline` | localization | any |
| `localization_title_value_contains_colon` | localization | any |
| `location_auto_modifier_nonfunctional` | modifier | location |
| `location_rank_invalid_hamlet` | enum | location |
| `location_rank_invalid_metropolis` | enum | location |
| `location_rank_invalid_village` | enum | location |
| `makescope_loses_type_needed_for_custom_data_function` | gui | any |
| `managed_sandbox_conda_run_hang` | workflow | any |
| `mapmode_dds_incomplete_mips` | gui | any |
| `mapmode_pinned_by_default_field_invalid` | gui | any |
| `mapmode_shading_faked_with_dark_map_color` | gui | location |
| `marked_local_variable_cleanup_missing` | script | any |
| `market_scope_set_variable_unsupported` | scope | global |
| `metadata_requires_empty_relationships_array` | framework | any |
| `missing_localization_for_new_modifier_price_auto_modifier_definitions` | localization | any |
| `mod_io_geticon_without_matching_texture` | gui | international_organization |
| `modifier_icon_duplicate_vanilla_key` | gui | any |
| `modifier_icon_not_effect_field` | gui | any |
| `monthly_country_pulse_callback_missing_participation_gate` | on_action | country |
| `monthly_country_pulse_event_without_delay` | on_action | country |
| `multiply_divide_variable_nonexistent` | script | any |
| `multiply_global_variable_nonexistent` | scope | any |
| `music_player_tracks_as_scripted_playback_rules` | script | any |
| `nested_location_scope_plain_var_reads_location_store` | scope | location |
| `noncapital_building_country_effects_via_capital_country_modifier` | modifier | country |
| `none_available_msg_key_missing_trigger_no_icon` | localization | any |
| `num_of_advances_researched_broken_eu5_1_3` | scope | country |
| `on_action_effect_block_singleton` | script | any |
| `on_action_global_root_remove_variable_noop` | on_action | global |
| `on_action_simulates_generic_action_actor_context` | scope | country |
| `on_action_war_gate_missing_winner_check` | scope | on_action |
| `one_shot_completion_gate_never_reset_on_multi_cycle_resume` | script | country |
| `ordered_in_global_list_limit_unguarded_var` | script | any |
| `ordered_in_global_list_stale_rank_rebuild` | script | any |
| `ordered_key_variable_map_oversized_max` | scope | variable_map |
| `ordered_scope_without_explicit_max` | scope | any |
| `parentanchor_under_hbox_vbox` | gui | any |
| `percent_size_under_hbox_vbox` | gui | any |
| `positive_sign_in_float_literal` | scripted_values | any |
| `preceding_has_variable_does_not_guard_a_later_raw_two_variable_comparison` | script | any |
| `price_gold_field_rejects_dynamic_scriptvalue` | script | country |
| `price_missing_cost_modifier_type` | modifier | country |
| `price_requires_cost_modifier_type` | script | any |
| `price_resource_inject_treated_as_additive` | compatibility | price |
| `production_method_base_profit_too_high` | script | any |
| `production_method_invalid_goods_aliases` | script | any |
| `progressbar_default_max_is_one` | gui | any |
| `prosperity_value_is_fractional` | script | location |
| `python_boolean_token_in_common_script` | script | any |
| `random_list_branch_modifier_filter` | script | any |
| `random_list_inside_random` | script | any |
| `raw_trigger_count_has_no_live_tooltip_value` | gui | country |
| `recurring_silent_event_loop_without_guard` | event | country |
| `religion_conversion_need_scope_mismatch` | script | location |
| `remove_trait_missing_trait_prefix` | event | character |
| `removed_setting_leaves_unset_variable_reads` | framework | global |
| `replace_prefix_requires_guaranteed_base_entry` | script | any |
| `replaced_building_reuses_vanilla_unique_production_method_id` | building | any |
| `resolution_ai_will_select_instead_of_vote_fields` | scope | any |
| `root_scope_in_situation_on_monthly` | scope | any |
| `same_chain_set_variable_not_visible_to_nested_trigger_during_tooltip_preview` | script | any |
| `same_id_database_override_missing_replace_prefix` | script | any |
| `save_scope_as_used_in_trigger_context` | scope | generic_actions |
| `saved_scope_name_must_match_save_scope_as_exactly` | scope | any |
| `script_value_inline_subexpr_variable_refs` | encoding | any |
| `scripted_effect_duplicate_without_replace` | compatibility | scripted_effect |
| `scripted_effect_io_variable_change_needs_effect_localization` | script | international_organization |
| `scripted_trigger_called_from_wrong_entry_scope` | scope | any |
| `scripted_trigger_top_level_in_scripted_effects` | script | scripted_effects |
| `scripted_trigger_typed_parameter_double_prefix` | script | building |
| `select_trigger_custom_target_flag` | scope | any |
| `select_trigger_world_source_reads_previous_target` | scope | any |
| `set_parent_size_to_minimum_vbox_needs_leaf_minimumsize_for_width` | gui | any |
| `shared_gui_type_default_vs_per_instance_placeholder_block` | gui | any |
| `shared_texticon_glyphs_render_at_inconsistent_pixel_size_across_icon_names` | gui | any |
| `simple_assign_trigger_not_equal_operator` | trigger | any |
| `situation_custom_mapmode_not_script_field` | gui | any |
| `situation_missing_name_and_description_localization` | localization | any |
| `situation_outcome_card_visible_without_outcomes` | gui | any |
| `situation_panel_empty_subheader_row` | gui | any |
| `static_modifier_full_replace_for_numeric_delta` | compatibility | any |
| `static_modifier_missing_name_localization` | localization | modifier |
| `subject_loyalty_modifier_is_points` | modifier | country |
| `subjugation_effect_hardcodes_vassal_subject_type` | scope | country |
| `temporary_local_variables_must_be_removed` | scope | any |
| `temporary_scope_name_collides_with_permanent_scope` | scope | any |
| `tooltip_requirements_list_maximumsize_without_matching_minimumsize_override` | gui | any |
| `tooltip_table_column_field_text_no_width_cap_overflows_fixed_width_stringpairlist` | gui | any |
| `trade_efficiency_nonexistent` | modifier | country |
| `trade_monopoly_wrong_goods_metrics` | script | international_organization |
| `trade_route_all_goods_per_good_expansion` | performance | international_organization |
| `trigger_event_invalid_in_scripted_effects` | script | any |
| `trigger_loc_missing_first_perspective` | localization | any |
| `try_replace_only_needed_for_existing_modifier_name_override` | modifier | location |
| `unquoted_paren_event_target_link_as_script_value` | event | country |
| `utf8_bom_mandatory_on_common_scripts` | encoding | any |
| `v1_3_cost_modifier_renamed_to_efficiency` | modifier | any |
| `v1_3_event_outcome_enum_good_bad_rejected` | event | any |
| `validator_modifier_check_ignores_nested_scales_with_operators` | workflow | any |
| `value_expression_clamp_direction_reversed` | scope | any |
| `vanilla_event_override_uses_replace_or_late_file` | event | any |
| `var_comparison_unset_crash` | script | any |
| `var_optional_scope_silent_fail_nested_random_list` | scope | any |
| `var_read_without_outer_scope_guard` | scope | any |
| `variable_list_remove_wrong_effect` | script | any |
| `variable_list_wrong_iteration_syntax` | script | any |
| `variable_map_callback_root_in_generic_action` | scope | variable_map |
| `variable_map_key_iterator_scope_used_for_map_read` | scope | variable_map |
| `variable_map_owner_read_from_item_iterator_scope` | scope | variable_map |
| `variable_map_reread_as_confirmation_gate` | event | variable_map |
| `variable_map_scope_link_used_direct_rhs` | scope | variable_map |
| `variable_map_value_inline_math_block` | scope | any |
| `variable_prefix_must_be_var` | scripted_values | any |
| `while_waiting_for_instant_building_level` | script | building |
| `yaml_localization_non_ascii_quotes` | localization | any |
| `gui_parser_uppercase_types_group_ignored` | gui | any |
| `offline_preview_samples_detached_from_current_data` | workflow | any |
| `offline_preview_detail_crops_use_fixed_coordinates` | workflow | any |
| `gui_estate_hover_missing_typed_context` | gui | country |
| `gui_goods_name_from_static_key_helper` | gui | any |
| `gui_template_inside_types_group` | gui | any |
| `secret_or_api_key_exposure_in_commands_or_tracebacks` | workshop_and_secrets | any |
| `steam_ugc_non_english_partial_update_clears_sibling_field` | workshop_and_secrets | any |
| `windows_worktree_remove_traverses_ntfs_junction` | workflow | any |
