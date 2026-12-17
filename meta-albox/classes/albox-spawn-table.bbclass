# Generate spawn-core's application table from the complete image rootfs.
ALBOX_SPAWN_TABLE_GENERATOR = "${@bb.utils.which(d.getVar('BBPATH'), 'files/generate-spawn-table.py') or ''}"
do_rootfs[file-checksums] += "${ALBOX_SPAWN_TABLE_GENERATOR}:True"

python albox_generate_spawn_table() {
    import importlib.util
    import os

    generator_path = d.getVar('ALBOX_SPAWN_TABLE_GENERATOR')
    if not generator_path or not os.path.isfile(generator_path):
        bb.fatal('albox-spawn-table: generate-spawn-table.py not found on BBPATH')
    spec = importlib.util.spec_from_file_location('albox_spawn_table_generator', generator_path)
    if spec is None or spec.loader is None:
        bb.fatal('albox-spawn-table: cannot load generator %s' % generator_path)
    generator = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(generator)
        image_root = d.getVar('IMAGE_ROOTFS')
        apps_root = os.path.join(image_root, 'usr/apps')
        table = generator.generate(apps_root) if os.path.isdir(apps_root) else ''
    except Exception as error:
        bb.fatal('albox-spawn-table: %s' % error)
    target = os.path.join(image_root, 'etc/albox-dispatch/spawn.table')
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with open(target, 'w', encoding='utf-8') as stream:
        stream.write(table)
    os.chmod(target, 0o644)
}

ROOTFS_POSTPROCESS_COMMAND:append = " albox_generate_spawn_table;"
