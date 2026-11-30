import unreal
import os
import json


# Phase 1: Get selected actors
def get_selected_actors():

    actor_subsystem = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)

    actors = actor_subsystem.get_selected_level_actors()

    return actors


# Phase 2: Filter mesh actors
def filter_mesh_actors(actors):

    mesh_actors = []

    excluded_keywords = [
        "skysphere",
        "sky_sphere",
        "sky sphere",
        "ultra_dynamic_sky",
        "ultradynamicsky",
        "ultra dynamic sky",
    ]

    for actor in actors:

        actor_name = actor.get_actor_label().lower()
        class_name = actor.get_class().get_name().lower()

        # Exclude sky actors
        if any(
            keyword in actor_name or keyword in class_name
            for keyword in excluded_keywords
        ):

            print(f"Excluded actor: {actor.get_actor_label()} | Sky system")

            continue

        components = actor.get_components_by_class(unreal.MeshComponent)

        if components:
            mesh_actors.append(actor)

    return mesh_actors


# Phase 3: Retrieve materials
def get_actor_materials(actor):

    materials = []

    components = actor.get_components_by_class(unreal.MeshComponent)

    for component in components:

        component_materials = component.get_materials()

        for material in component_materials:

            if material:
                materials.append(material)

    return materials


# Phase 4: Retrieve textures
def get_material_textures(material):

    textures = []

    if isinstance(material, unreal.Material):

        textures = unreal.MaterialEditingLibrary.get_used_textures(material)

    elif isinstance(material, unreal.MaterialInstanceConstant):

        parameter_names = unreal.MaterialEditingLibrary.get_texture_parameter_names(
            material
        )

        for name in parameter_names:

            texture = unreal.MaterialEditingLibrary.get_material_instance_texture_parameter_value(
                material, name
            )

            if texture:
                textures.append(texture)

    return textures


# Phase 5: Retrieve texture dimensions
def get_texture_dimensions(texture):

    asset_data = unreal.EditorAssetLibrary.find_asset_data(texture.get_path_name())

    dimensions = asset_data.get_tag_value("Dimensions")

    if dimensions:

        try:

            width, height = map(int, dimensions.split("x"))

            return width, height

        except ValueError:

            return None, None

    return None, None


# Phase 7: Sensitive texture protection
def is_safe_to_optimize(texture):

    name = texture.get_name().lower()
    path = texture.get_path_name()

    if not isinstance(texture, unreal.Texture2D):
        return False, "Not a Texture2D"

    if not path.startswith("/Game/"):
        return False, "Outside project content"

    protected_keywords = [
        "default",
        "wind",
        "dirlen",
        "posparent",
        "pivot",
        "animation",
        "lut",
        "vat",
    ]

    for keyword in protected_keywords:

        if keyword in name:
            return False, f"Protected keyword: {keyword}"

    # Additional protection for known UDS paths
    sky_keywords = [
        "ultra_dynamic_sky",
        "ultradynamicsky",
        "ultra dynamic sky",
        "skysphere",
        "sky_sphere",
    ]

    for keyword in sky_keywords:

        if keyword in path.lower():
            return False, "Sky system texture"

    width, height = get_texture_dimensions(texture)

    if not width or not height:
        return False, "Dimensions unavailable"

    if width != height:
        return False, "Non-square texture"

    if width <= 512:
        return False, "Small texture"

    return True, "Passed initial safety checks"


# Phase 8.1: Define backup file location
def get_backup_path():

    saved_dir = unreal.Paths.project_saved_dir()

    backup_folder = os.path.join(saved_dir, "LevelTextureManager")

    os.makedirs(backup_folder, exist_ok=True)

    backup_path = os.path.join(backup_folder, "texture_backup.json")

    return os.path.abspath(backup_path)


# Phase 8.2: Load existing JSON backup
def load_backup():

    backup_path = get_backup_path()

    if os.path.exists(backup_path):

        with open(backup_path, "r", encoding="utf-8") as file:

            backup = json.load(file)

        if not isinstance(backup, dict):
            raise ValueError("Invalid texture backup format")

        return backup

    return {}


# Phase 8.3: Store original texture settings
def backup_texture_settings(textures):

    backup = load_backup()

    new_entries = 0

    for texture in textures:

        texture_path = texture.get_path_name()

        # Preserve original backup entries
        if texture_path not in backup:

            width, height = get_texture_dimensions(texture)

            original_max_size = texture.get_editor_property("max_texture_size")

            backup[texture_path] = {
                "original_width": width,
                "original_height": height,
                "original_max_texture_size": original_max_size,
            }

            new_entries += 1

    backup_path = get_backup_path()

    temp_path = backup_path + ".tmp"

    with open(temp_path, "w", encoding="utf-8") as file:

        json.dump(backup, file, indent=4)

    os.replace(temp_path, backup_path)

    print("\n----- BACKUP SUMMARY -----")

    print(f"New textures backed up: {new_entries}")
    print(f"Total backed up textures: {len(backup)}")
    print(f"Backup location: {backup_path}")


def estimate_texture_memory(width, height):

    bytes_per_pixel = 4

    memory_bytes = width * height * bytes_per_pixel

    memory_mib = memory_bytes / (1024 * 1024)

    return memory_mib


def apply_texture_size(texture, new_max_size):

    previous_size = texture.get_editor_property("max_texture_size")

    try:
        texture.set_editor_property("max_texture_size", new_max_size)

        saved = unreal.EditorAssetLibrary.save_loaded_asset(texture)

        if saved:
            return True

        unreal.log_error(f"Save failed: {texture.get_name()}")

    except Exception as error:
        unreal.log_error(f"{texture.get_name()} | {error}")

    # Rollback
    try:
        texture.set_editor_property("max_texture_size", previous_size)

        unreal.log_warning(
            f"Operation failed: {texture.get_name()}. "
            f"Property reverted to {previous_size} in memory. "
            "Please check the error and try again."
        )

    except Exception as error:
        unreal.log_error(f"Rollback failed: {texture.get_name()} | {error}")

    return False


# Phase 9: Decrease resolution preview
def decrease_texture_resolution(textures, preview=True):

    proposed_changes = 0
    optimized = 0
    skipped = 0
    failed = 0

    total_memory_before = 0.0
    total_memory_after = 0.0
    applied_memory_savings = 0.0

    print("\n----- RESOLUTION DECREASE REPORT -----")

    for texture in textures:

        width, height = get_texture_dimensions(texture)

        if not width or not height:

            skipped += 1
            continue

        current_max_size = texture.get_editor_property("max_texture_size")

        if current_max_size == 0:

            current_max_size = max(width, height)

        else:

            current_max_size = min(current_max_size, max(width, height))

        if current_max_size <= 512:

            print(f"Skipped: {texture.get_name()} | Minimum size reached")

            skipped += 1
            continue

        new_max_size = max(512, current_max_size // 2)
        memory_before = estimate_texture_memory(current_max_size, current_max_size)

        memory_after = estimate_texture_memory(new_max_size, new_max_size)

        total_memory_before += memory_before
        total_memory_after += memory_after

        proposed_changes += 1

        if preview:

            print(
                f"Preview: {texture.get_name()} | {current_max_size} --> {new_max_size}"
            )

        else:
            if apply_texture_size(texture, new_max_size):
                optimized += 1
                applied_memory_savings += memory_before - memory_after
                print(
                    f"Optimized: {texture.get_name()} | {current_max_size} --> {new_max_size}"
                )
            else:
                failed += 1

    print("\n----- OPTIMIZATION SUMMARY -----")

    print(f"Preview mode: {preview}")
    print(f"Proposed changes: {proposed_changes}")
    print(f"Successfully optimized and saved: {optimized}")
    print(f"Skipped textures: {skipped}")
    print(f"Failed textures: {failed}")
    memory_saved = total_memory_before - total_memory_after
    if total_memory_before > 0:
        savings_percentage = (memory_saved / total_memory_before) * 100
    else:
        savings_percentage = 0.0

    print("\n----- ESTIMATED MEMORY SAVINGS -----")
    print(f"Memory before: {total_memory_before:.2f} MiB")
    print(f"Projected memory after: {total_memory_after:.2f} MiB")
    print(f"Projected savings: {memory_saved:.2f} MiB")
    print(f"Projected reduction: {savings_percentage:.2f}%")
    if not preview:
        print(f"Applied estimated savings: {applied_memory_savings:.2f} MiB")

    report = (
        f"----- OPTIMIZATION REPORT -----\n"
        f"Preview mode: {preview}\n"
        f"Proposed changes: {proposed_changes}\n"
        f"Successfully optimized: {optimized}\n"
        f"Skipped textures: {skipped}\n"
        f"Failed textures: {failed}\n\n"
        f"----- ESTIMATED MEMORY -----\n"
        f"Memory before: {total_memory_before:.2f} MiB\n"
        f"Projected memory after: {total_memory_after:.2f} MiB\n"
        f"Projected savings: {memory_saved:.2f} MiB\n"
        f"Projected reduction: {savings_percentage:.2f}%\n"
    )

    if not preview:
        report += f"Applied estimated savings: " f"{applied_memory_savings:.2f} MiB\n"

    return report


def restore_texture_resolution(textures, preview=True):

    backup = load_backup()

    proposed_changes = 0
    restored = 0
    skipped = 0
    failed = 0

    print("\n----- RESOLUTION RESTORE REPORT -----")

    for texture in textures:

        texture_path = texture.get_path_name()

        if texture_path not in backup:
            print(f"Skipped: {texture.get_name()} | No backup found")
            skipped += 1
            continue

        original_max_size = backup[texture_path]["original_max_texture_size"]

        current_max_size = texture.get_editor_property("max_texture_size")

        if current_max_size == original_max_size:
            print(f"Skipped: {texture.get_name()} | Already original")
            skipped += 1
            continue

        proposed_changes += 1

        if preview:
            print(
                f"Preview: {texture.get_name()} | {current_max_size} --> {original_max_size}"
            )

        else:
            if apply_texture_size(texture, original_max_size):
                restored += 1
                print(
                    f"Restored: {texture.get_name()} | {current_max_size} --> {original_max_size}"
                )
            else:
                failed += 1

    print("\n----- RESTORE SUMMARY -----")
    print(f"Preview mode: {preview}")
    print(f"Proposed changes: {proposed_changes}")
    print(f"Successfully restored and saved: {restored}")
    print(f"Skipped textures: {skipped}")
    print(f"Failed textures: {failed}")
    report = (
        f"----- RESOLUTION RESTORE REPORT -----\n"
        f"Preview mode: {preview}\n"
        f"Proposed changes: {proposed_changes}\n"
        f"Successfully restored: {restored}\n"
        f"Skipped textures: {skipped}\n"
        f"Failed textures: {failed}\n"
    )

    return report


def increase_texture_resolution(textures, preview=True):

    backup = load_backup()

    proposed_changes = 0
    increased = 0
    skipped = 0
    failed = 0

    print("\n----- RESOLUTION INCREASE REPORT -----")

    for texture in textures:

        texture_path = texture.get_path_name()

        if texture_path not in backup:
            print(f"Skipped: {texture.get_name()} | No backup found")
            skipped += 1
            continue

        original_width = backup[texture_path]["original_width"]
        original_height = backup[texture_path]["original_height"]
        original_max_size = backup[texture_path]["original_max_texture_size"]

        source_size = max(original_width, original_height)

        if original_max_size == 0:
            original_limit = source_size
        else:
            original_limit = min(original_max_size, source_size)

        current_max_size = texture.get_editor_property("max_texture_size")

        if current_max_size == 0:
            current_max_size = source_size
        else:
            current_max_size = min(current_max_size, source_size)

        if current_max_size >= original_limit:
            print(f"Skipped: {texture.get_name()} | Original limit reached")
            skipped += 1
            continue

        new_max_size = min(original_limit, current_max_size * 2)

        proposed_changes += 1

        if preview:
            print(
                f"Preview: {texture.get_name()} | {current_max_size} --> {new_max_size}"
            )

        else:
            if apply_texture_size(texture, new_max_size):
                increased += 1
                print(
                    f"Increased: {texture.get_name()} | {current_max_size} --> {new_max_size}"
                )
            else:
                failed += 1

    print("\n----- INCREASE SUMMARY -----")
    print(f"Preview mode: {preview}")
    print(f"Proposed changes: {proposed_changes}")
    print(f"Successfully increased and saved: {increased}")
    print(f"Skipped textures: {skipped}")
    print(f"Failed textures: {failed}")
    report = (
        f"----- RESOLUTION INCREASE REPORT -----\n"
        f"Preview mode: {preview}\n"
        f"Proposed changes: {proposed_changes}\n"
        f"Successfully increased: {increased}\n"
        f"Skipped textures: {skipped}\n"
        f"Failed textures: {failed}\n"
    )

    return report


# Main function
def run(operation="preview"):

    actors = get_selected_actors()
    if not actors:
        unreal.log_warning("No actors selected")
        return "No actors selected.\nPlease select mesh actors in the level."

    mesh_actors = filter_mesh_actors(actors)
    if not mesh_actors:
        unreal.log_warning("No eligible mesh actors selected")
        return (
            "No eligible mesh actors selected.\n"
            "Please select supported mesh actors.\n"
            "Sky systems and unsupported actors are excluded."
        )

    seen_textures = set()
    unique_textures = []
    total_textures = 0

    optimization_candidates = []
    protected_textures = []

    print("----- LEVEL TEXTURE REPORT -----")

    for actor in mesh_actors:

        print(f"\nActor: {actor.get_actor_label()}")

        materials = get_actor_materials(actor)

        for material in materials:

            print(f"    Material: {material.get_name()}")

            textures = get_material_textures(material)

            if not textures:
                print("        No textures detected")

            for texture in textures:

                total_textures += 1

                texture_path = texture.get_path_name()

                width, height = get_texture_dimensions(texture)

                is_safe, reason = is_safe_to_optimize(texture)

                if is_safe:
                    safety_status = "Optimization Candidate"
                else:
                    safety_status = f"Protected ({reason})"

                if texture_path not in seen_textures:

                    seen_textures.add(texture_path)
                    unique_textures.append(texture)

                    status = "Unique"

                    if is_safe:
                        optimization_candidates.append(texture)
                    else:
                        protected_textures.append(texture)

                else:
                    status = "Shared"

                if width and height:
                    print(
                        f"        Texture: {texture.get_name()} | "
                        f"{width} x {height} | {status} | {safety_status}"
                    )
                else:
                    print(
                        f"        Texture: {texture.get_name()} | "
                        f"Dimensions unavailable | {status} | {safety_status}"
                    )

    # Actor scan summary

    print("\n----- SCAN SUMMARY -----")

    print(f"Selected actors: {len(actors)}")
    print(f"Mesh actors: {len(mesh_actors)}")
    print(f"Skipped actors: {len(actors) - len(mesh_actors)}")

    # Texture summary

    print("\n----- TEXTURE SUMMARY -----")

    print(f"Total texture references: {total_textures}")
    print(f"Unique textures: {len(unique_textures)}")
    print(f"Duplicate references: {total_textures - len(unique_textures)}")

    # Safety summary

    print("\n----- OPTIMIZATION SAFETY SUMMARY -----")

    print(f"Optimization candidates: {len(optimization_candidates)}")
    print(f"Protected textures: {len(protected_textures)}")

    # Check eligible textures

    if not optimization_candidates:
        unreal.log_warning("No eligible textures found")

        return (
            "No eligible textures found.\n\n"
            f"Selected actors: {len(actors)}\n"
            f"Unique textures: {len(unique_textures)}\n"
            f"Protected textures: {len(protected_textures)}\n\n"
            "No texture settings were modified."
        )
    # Backup original texture settings

    try:
        backup_texture_settings(optimization_candidates)

    except Exception as error:

        unreal.log_error(f"Backup failed: {error}")
        return

    scan_report = (
        f"----- SCAN SUMMARY -----\n"
        f"Selected actors: {len(actors)}\n"
        f"Mesh actors: {len(mesh_actors)}\n"
        f"Total texture references: {total_textures}\n"
        f"Unique textures: {len(unique_textures)}\n"
        f"Duplicate references: {total_textures - len(unique_textures)}\n"
        f"Optimization candidates: {len(optimization_candidates)}\n"
        f"Protected textures: {len(protected_textures)}\n\n"
    )

    # Execute selected operation

    if operation == "preview":
        operation_report = decrease_texture_resolution(
            optimization_candidates, preview=True
        )

    elif operation == "decrease":
        operation_report = decrease_texture_resolution(
            optimization_candidates, preview=False
        )

    elif operation == "increase":
        operation_report = increase_texture_resolution(
            optimization_candidates, preview=False
        )

    elif operation == "restore":
        operation_report = restore_texture_resolution(
            optimization_candidates, preview=False
        )

    else:
        unreal.log_warning("Invalid operation")
        return "Invalid operation"

    return scan_report + operation_report
