
dmmdf:     file format elf64-x86-64


Disassembly of section .init:

0000000000404cd8 <_init>:
  404cd8:	sub    $0x8,%rsp
  404cdc:	mov    0x226305(%rip),%rax        # 62afe8 <__gmon_start__>
  404ce3:	test   %rax,%rax
  404ce6:	je     404ced <_init+0x15>
  404ce8:	callq  405550 <.plt.got+0x10>
  404ced:	add    $0x8,%rsp
  404cf1:	retq   

Disassembly of section .plt:

0000000000404d00 <.plt>:
  404d00:	pushq  0x226302(%rip)        # 62b008 <_GLOBAL_OFFSET_TABLE_+0x8>
  404d06:	jmpq   *0x226304(%rip)        # 62b010 <_GLOBAL_OFFSET_TABLE_+0x10>
  404d0c:	nopl   0x0(%rax)

0000000000404d10 <os_mutex2_init@plt>:
  404d10:	jmpq   *0x226302(%rip)        # 62b018 <os_mutex2_init>
  404d16:	pushq  $0x0
  404d1b:	jmpq   404d00 <.plt>

0000000000404d20 <bmeta_bakset_init_from_buf@plt>:
  404d20:	jmpq   *0x2262fa(%rip)        # 62b020 <bmeta_bakset_init_from_buf>
  404d26:	pushq  $0x1
  404d2b:	jmpq   404d00 <.plt>

0000000000404d30 <strtoll@plt>:
  404d30:	jmpq   *0x2262f2(%rip)        # 62b028 <strtoll@GLIBC_2.2.5>
  404d36:	pushq  $0x2
  404d3b:	jmpq   404d00 <.plt>

0000000000404d40 <sprintf@plt>:
  404d40:	jmpq   *0x2262ea(%rip)        # 62b030 <sprintf@GLIBC_2.2.5>
  404d46:	pushq  $0x3
  404d4b:	jmpq   404d00 <.plt>

0000000000404d50 <mout_get_local_code@plt>:
  404d50:	jmpq   *0x2262e2(%rip)        # 62b038 <mout_get_local_code>
  404d56:	pushq  $0x4
  404d5b:	jmpq   404d00 <.plt>

0000000000404d60 <dcr3_dll_group_get_ok_ep_arr@plt>:
  404d60:	jmpq   *0x2262da(%rip)        # 62b040 <dcr3_dll_group_get_ok_ep_arr>
  404d66:	pushq  $0x5
  404d6b:	jmpq   404d00 <.plt>

0000000000404d70 <ini_leave@plt>:
  404d70:	jmpq   *0x2262d2(%rip)        # 62b048 <ini_leave>
  404d76:	pushq  $0x6
  404d7b:	jmpq   404d00 <.plt>

0000000000404d80 <rfil_hdr_set_min_exec_ver@plt>:
  404d80:	jmpq   *0x2262ca(%rip)        # 62b050 <rfil_hdr_set_min_exec_ver>
  404d86:	pushq  $0x7
  404d8b:	jmpq   404d00 <.plt>

0000000000404d90 <mem_malloc_ex@plt>:
  404d90:	jmpq   *0x2262c2(%rip)        # 62b058 <mem_malloc_ex>
  404d96:	pushq  $0x8
  404d9b:	jmpq   404d00 <.plt>

0000000000404da0 <os_dir_close@plt>:
  404da0:	jmpq   *0x2262ba(%rip)        # 62b060 <os_dir_close>
  404da6:	pushq  $0x9
  404dab:	jmpq   404d00 <.plt>

0000000000404db0 <ctl_sys_destory@plt>:
  404db0:	jmpq   *0x2262b2(%rip)        # 62b068 <ctl_sys_destory>
  404db6:	pushq  $0xa
  404dbb:	jmpq   404d00 <.plt>

0000000000404dc0 <rt_memobj_mem2_pool_create_low@plt>:
  404dc0:	jmpq   *0x2262aa(%rip)        # 62b070 <rt_memobj_mem2_pool_create_low>
  404dc6:	pushq  $0xb
  404dcb:	jmpq   404d00 <.plt>

0000000000404dd0 <strtoul@plt>:
  404dd0:	jmpq   *0x2262a2(%rip)        # 62b078 <strtoul@GLIBC_2.2.5>
  404dd6:	pushq  $0xc
  404ddb:	jmpq   404d00 <.plt>

0000000000404de0 <os_file_gen_page_checksum@plt>:
  404de0:	jmpq   *0x22629a(%rip)        # 62b080 <os_file_gen_page_checksum>
  404de6:	pushq  $0xd
  404deb:	jmpq   404d00 <.plt>

0000000000404df0 <rfil_hdr_get_ver@plt>:
  404df0:	jmpq   *0x226292(%rip)        # 62b088 <rfil_hdr_get_ver>
  404df6:	pushq  $0xe
  404dfb:	jmpq   404d00 <.plt>

0000000000404e00 <ctl_info_get_low@plt>:
  404e00:	jmpq   *0x22628a(%rip)        # 62b090 <ctl_info_get_low>
  404e06:	pushq  $0xf
  404e0b:	jmpq   404d00 <.plt>

0000000000404e10 <dcr3_dll_get_group_seq_by_type@plt>:
  404e10:	jmpq   *0x226282(%rip)        # 62b098 <dcr3_dll_get_group_seq_by_type>
  404e16:	pushq  $0x10
  404e1b:	jmpq   404d00 <.plt>

0000000000404e20 <rfil_hdr_set_ckpt_lsn_fil@plt>:
  404e20:	jmpq   *0x22627a(%rip)        # 62b0a0 <rfil_hdr_set_ckpt_lsn_fil>
  404e26:	pushq  $0x11
  404e2b:	jmpq   404d00 <.plt>

0000000000404e30 <pinfo_gen_fil_system@plt>:
  404e30:	jmpq   *0x226272(%rip)        # 62b0a8 <pinfo_gen_fil_system>
  404e36:	pushq  $0x12
  404e3b:	jmpq   404d00 <.plt>

0000000000404e40 <rfil_chksum_calc@plt>:
  404e40:	jmpq   *0x22626a(%rip)        # 62b0b0 <rfil_chksum_calc>
  404e46:	pushq  $0x13
  404e4b:	jmpq   404d00 <.plt>

0000000000404e50 <strlen@plt>:
  404e50:	jmpq   *0x226262(%rip)        # 62b0b8 <strlen@GLIBC_2.2.5>
  404e56:	pushq  $0x14
  404e5b:	jmpq   404d00 <.plt>

0000000000404e60 <vtd3_sys_close@plt>:
  404e60:	jmpq   *0x22625a(%rip)        # 62b0c0 <vtd3_sys_close>
  404e66:	pushq  $0x15
  404e6b:	jmpq   404d00 <.plt>

0000000000404e70 <ini_enter@plt>:
  404e70:	jmpq   *0x226252(%rip)        # 62b0c8 <ini_enter>
  404e76:	pushq  $0x16
  404e7b:	jmpq   404d00 <.plt>

0000000000404e80 <os_thread_self_id@plt>:
  404e80:	jmpq   *0x22624a(%rip)        # 62b0d0 <os_thread_self_id>
  404e86:	pushq  $0x17
  404e8b:	jmpq   404d00 <.plt>

0000000000404e90 <mout_build_format_and_example_help_info@plt>:
  404e90:	jmpq   *0x226242(%rip)        # 62b0d8 <mout_build_format_and_example_help_info>
  404e96:	pushq  $0x18
  404e9b:	jmpq   404d00 <.plt>

0000000000404ea0 <bak2_bakset_deinit@plt>:
  404ea0:	jmpq   *0x22623a(%rip)        # 62b0e0 <bak2_bakset_deinit>
  404ea6:	pushq  $0x19
  404eab:	jmpq   404d00 <.plt>

0000000000404eb0 <strncpy@plt>:
  404eb0:	jmpq   *0x226232(%rip)        # 62b0e8 <strncpy@GLIBC_2.2.5>
  404eb6:	pushq  $0x1a
  404ebb:	jmpq   404d00 <.plt>

0000000000404ec0 <dmdcr_cfg_get_dcr_path@plt>:
  404ec0:	jmpq   *0x22622a(%rip)        # 62b0f0 <dmdcr_cfg_get_dcr_path>
  404ec6:	pushq  $0x1b
  404ecb:	jmpq   404d00 <.plt>

0000000000404ed0 <ini_clear_trash@plt>:
  404ed0:	jmpq   *0x226222(%rip)        # 62b0f8 <ini_clear_trash>
  404ed6:	pushq  $0x1c
  404edb:	jmpq   404d00 <.plt>

0000000000404ee0 <os_file_write_by_offset@plt>:
  404ee0:	jmpq   *0x22621a(%rip)        # 62b100 <os_file_write_by_offset>
  404ee6:	pushq  $0x1d
  404eeb:	jmpq   404d00 <.plt>

0000000000404ef0 <os_file_open_normal@plt>:
  404ef0:	jmpq   *0x226212(%rip)        # 62b108 <os_file_open_normal>
  404ef6:	pushq  $0x1e
  404efb:	jmpq   404d00 <.plt>

0000000000404f00 <ctl_read_from_file@plt>:
  404f00:	jmpq   *0x22620a(%rip)        # 62b110 <ctl_read_from_file>
  404f06:	pushq  $0x1f
  404f0b:	jmpq   404d00 <.plt>

0000000000404f10 <os_file_read_by_offset_normal@plt>:
  404f10:	jmpq   *0x226202(%rip)        # 62b118 <os_file_read_by_offset_normal>
  404f16:	pushq  $0x20
  404f1b:	jmpq   404d00 <.plt>

0000000000404f20 <bbkp_decode_piece_header@plt>:
  404f20:	jmpq   *0x2261fa(%rip)        # 62b120 <bbkp_decode_piece_header>
  404f26:	pushq  $0x21
  404f2b:	jmpq   404d00 <.plt>

0000000000404f30 <ini_info_get@plt>:
  404f30:	jmpq   *0x2261f2(%rip)        # 62b128 <ini_info_get>
  404f36:	pushq  $0x22
  404f3b:	jmpq   404d00 <.plt>

0000000000404f40 <rfil_hdr_set_free@plt>:
  404f40:	jmpq   *0x2261ea(%rip)        # 62b130 <rfil_hdr_set_free>
  404f46:	pushq  $0x23
  404f4b:	jmpq   404d00 <.plt>

0000000000404f50 <ctl_sys_exit@plt>:
  404f50:	jmpq   *0x2261e2(%rip)        # 62b138 <ctl_sys_exit>
  404f56:	pushq  $0x24
  404f5b:	jmpq   404d00 <.plt>

0000000000404f60 <rfil_hdr_set_cmt_lsn@plt>:
  404f60:	jmpq   *0x2261da(%rip)        # 62b140 <rfil_hdr_set_cmt_lsn>
  404f66:	pushq  $0x25
  404f6b:	jmpq   404d00 <.plt>

0000000000404f70 <vtd3_sys_open@plt>:
  404f70:	jmpq   *0x2261d2(%rip)        # 62b148 <vtd3_sys_open>
  404f76:	pushq  $0x26
  404f7b:	jmpq   404d00 <.plt>

0000000000404f80 <mpp_cfg_sys_mutex_free@plt>:
  404f80:	jmpq   *0x2261ca(%rip)        # 62b150 <mpp_cfg_sys_mutex_free>
  404f86:	pushq  $0x27
  404f8b:	jmpq   404d00 <.plt>

0000000000404f90 <ini_get_value2@plt>:
  404f90:	jmpq   *0x2261c2(%rip)        # 62b158 <ini_get_value2>
  404f96:	pushq  $0x28
  404f9b:	jmpq   404d00 <.plt>

0000000000404fa0 <utl_tool_print_version@plt>:
  404fa0:	jmpq   *0x2261ba(%rip)        # 62b160 <utl_tool_print_version>
  404fa6:	pushq  $0x29
  404fab:	jmpq   404d00 <.plt>

0000000000404fb0 <os_asm_env_init@plt>:
  404fb0:	jmpq   *0x2261b2(%rip)        # 62b168 <os_asm_env_init>
  404fb6:	pushq  $0x2a
  404fbb:	jmpq   404d00 <.plt>

0000000000404fc0 <os_dir_get_first_file@plt>:
  404fc0:	jmpq   *0x2261aa(%rip)        # 62b170 <os_dir_get_first_file>
  404fc6:	pushq  $0x2b
  404fcb:	jmpq   404d00 <.plt>

0000000000404fd0 <memcpy@plt>:
  404fd0:	jmpq   *0x2261a2(%rip)        # 62b178 <memcpy@GLIBC_2.14>
  404fd6:	pushq  $0x2c
  404fdb:	jmpq   404d00 <.plt>

0000000000404fe0 <mem_free@plt>:
  404fe0:	jmpq   *0x22619a(%rip)        # 62b180 <mem_free>
  404fe6:	pushq  $0x2d
  404feb:	jmpq   404d00 <.plt>

0000000000404ff0 <ctl_info_destory@plt>:
  404ff0:	jmpq   *0x226192(%rip)        # 62b188 <ctl_info_destory>
  404ff6:	pushq  $0x2e
  404ffb:	jmpq   404d00 <.plt>

0000000000405000 <aq_fprintf_inner@plt>:
  405000:	jmpq   *0x22618a(%rip)        # 62b190 <aq_fprintf_inner>
  405006:	pushq  $0x2f
  40500b:	jmpq   404d00 <.plt>

0000000000405010 <rfil_hdr_set_ver@plt>:
  405010:	jmpq   *0x226182(%rip)        # 62b198 <rfil_hdr_set_ver>
  405016:	pushq  $0x30
  40501b:	jmpq   404d00 <.plt>

0000000000405020 <ctl_sys_enter@plt>:
  405020:	jmpq   *0x22617a(%rip)        # 62b1a0 <ctl_sys_enter>
  405026:	pushq  $0x31
  40502b:	jmpq   404d00 <.plt>

0000000000405030 <time@plt>:
  405030:	jmpq   *0x226172(%rip)        # 62b1a8 <time@GLIBC_2.2.5>
  405036:	pushq  $0x32
  40503b:	jmpq   404d00 <.plt>

0000000000405040 <strcpy@plt>:
  405040:	jmpq   *0x22616a(%rip)        # 62b1b0 <strcpy@GLIBC_2.2.5>
  405046:	pushq  $0x33
  40504b:	jmpq   404d00 <.plt>

0000000000405050 <dcr3_dll_get_grp_info@plt>:
  405050:	jmpq   *0x226162(%rip)        # 62b1b8 <dcr3_dll_get_grp_info>
  405056:	pushq  $0x34
  40505b:	jmpq   404d00 <.plt>

0000000000405060 <srand@plt>:
  405060:	jmpq   *0x22615a(%rip)        # 62b1c0 <srand@GLIBC_2.2.5>
  405066:	pushq  $0x35
  40506b:	jmpq   404d00 <.plt>

0000000000405070 <blog_print_console@plt>:
  405070:	jmpq   *0x226152(%rip)        # 62b1c8 <blog_print_console>
  405076:	pushq  $0x36
  40507b:	jmpq   404d00 <.plt>

0000000000405080 <dcr3_dll_get_ep_seqno_by_dcr_seqno@plt>:
  405080:	jmpq   *0x22614a(%rip)        # 62b1d0 <dcr3_dll_get_ep_seqno_by_dcr_seqno>
  405086:	pushq  $0x37
  40508b:	jmpq   404d00 <.plt>

0000000000405090 <dcr3_sys_init@plt>:
  405090:	jmpq   *0x226142(%rip)        # 62b1d8 <dcr3_sys_init>
  405096:	pushq  $0x38
  40509b:	jmpq   404d00 <.plt>

00000000004050a0 <rfil_ver_to_number@plt>:
  4050a0:	jmpq   *0x22613a(%rip)        # 62b1e0 <rfil_ver_to_number>
  4050a6:	pushq  $0x39
  4050ab:	jmpq   404d00 <.plt>

00000000004050b0 <utl_version_to_number@plt>:
  4050b0:	jmpq   *0x226132(%rip)        # 62b1e8 <utl_version_to_number>
  4050b6:	pushq  $0x3a
  4050bb:	jmpq   404d00 <.plt>

00000000004050c0 <rfil_hdr_set_chksum@plt>:
  4050c0:	jmpq   *0x22612a(%rip)        # 62b1f0 <rfil_hdr_set_chksum>
  4050c6:	pushq  $0x3b
  4050cb:	jmpq   404d00 <.plt>

00000000004050d0 <mpp_cfg_sys_mutex_create@plt>:
  4050d0:	jmpq   *0x226122(%rip)        # 62b1f8 <mpp_cfg_sys_mutex_create>
  4050d6:	pushq  $0x3c
  4050db:	jmpq   404d00 <.plt>

00000000004050e0 <ctl_find_file_by_id@plt>:
  4050e0:	jmpq   *0x22611a(%rip)        # 62b200 <ctl_find_file_by_id>
  4050e6:	pushq  $0x3d
  4050eb:	jmpq   404d00 <.plt>

00000000004050f0 <strcasecmp@plt>:
  4050f0:	jmpq   *0x226112(%rip)        # 62b208 <strcasecmp@GLIBC_2.2.5>
  4050f6:	pushq  $0x3e
  4050fb:	jmpq   404d00 <.plt>

0000000000405100 <rfil_hdr_set_cmt_seqno@plt>:
  405100:	jmpq   *0x22610a(%rip)        # 62b210 <rfil_hdr_set_cmt_seqno>
  405106:	pushq  $0x3f
  40510b:	jmpq   404d00 <.plt>

0000000000405110 <cfg_get_asm_host_from_dcr@plt>:
  405110:	jmpq   *0x226102(%rip)        # 62b218 <cfg_get_asm_host_from_dcr>
  405116:	pushq  $0x40
  40511b:	jmpq   404d00 <.plt>

0000000000405120 <os_file_close@plt>:
  405120:	jmpq   *0x2260fa(%rip)        # 62b220 <os_file_close>
  405126:	pushq  $0x41
  40512b:	jmpq   404d00 <.plt>

0000000000405130 <os_file_flush@plt>:
  405130:	jmpq   *0x2260f2(%rip)        # 62b228 <os_file_flush>
  405136:	pushq  $0x42
  40513b:	jmpq   404d00 <.plt>

0000000000405140 <rfil_hdr_get_n_apply_ep@plt>:
  405140:	jmpq   *0x2260ea(%rip)        # 62b230 <rfil_hdr_get_n_apply_ep>
  405146:	pushq  $0x43
  40514b:	jmpq   404d00 <.plt>

0000000000405150 <rlog_dll_hook_init@plt>:
  405150:	jmpq   *0x2260e2(%rip)        # 62b238 <rlog_dll_hook_init>
  405156:	pushq  $0x44
  40515b:	jmpq   404d00 <.plt>

0000000000405160 <fflush@plt>:
  405160:	jmpq   *0x2260da(%rip)        # 62b240 <fflush@GLIBC_2.2.5>
  405166:	pushq  $0x45
  40516b:	jmpq   404d00 <.plt>

0000000000405170 <ini_get_str_value@plt>:
  405170:	jmpq   *0x2260d2(%rip)        # 62b248 <ini_get_str_value>
  405176:	pushq  $0x46
  40517b:	jmpq   404d00 <.plt>

0000000000405180 <aq_printf_inner@plt>:
  405180:	jmpq   *0x2260ca(%rip)        # 62b250 <aq_printf_inner>
  405186:	pushq  $0x47
  40518b:	jmpq   404d00 <.plt>

0000000000405190 <fil_sys_get_db@plt>:
  405190:	jmpq   *0x2260c2(%rip)        # 62b258 <fil_sys_get_db>
  405196:	pushq  $0x48
  40519b:	jmpq   404d00 <.plt>

00000000004051a0 <dcr3_dll_get_ep_info_by_type@plt>:
  4051a0:	jmpq   *0x2260ba(%rip)        # 62b260 <dcr3_dll_get_ep_info_by_type>
  4051a6:	pushq  $0x49
  4051ab:	jmpq   404d00 <.plt>

00000000004051b0 <dcr3_sys_get_ver@plt>:
  4051b0:	jmpq   *0x2260b2(%rip)        # 62b268 <dcr3_sys_get_ver>
  4051b6:	pushq  $0x4a
  4051bb:	jmpq   404d00 <.plt>

00000000004051c0 <rfil_hdr_get_status@plt>:
  4051c0:	jmpq   *0x2260aa(%rip)        # 62b270 <rfil_hdr_get_status>
  4051c6:	pushq  $0x4b
  4051cb:	jmpq   404d00 <.plt>

00000000004051d0 <utl_is_integer@plt>:
  4051d0:	jmpq   *0x2260a2(%rip)        # 62b278 <utl_is_integer>
  4051d6:	pushq  $0x4c
  4051db:	jmpq   404d00 <.plt>

00000000004051e0 <dmerr_get_err_desc@plt>:
  4051e0:	jmpq   *0x22609a(%rip)        # 62b280 <dmerr_get_err_desc>
  4051e6:	pushq  $0x4d
  4051eb:	jmpq   404d00 <.plt>

00000000004051f0 <dmdcr_cfg_sys_get@plt>:
  4051f0:	jmpq   *0x226092(%rip)        # 62b288 <dmdcr_cfg_sys_get>
  4051f6:	pushq  $0x4e
  4051fb:	jmpq   404d00 <.plt>

0000000000405200 <fil_sys_destroy@plt>:
  405200:	jmpq   *0x22608a(%rip)        # 62b290 <fil_sys_destroy>
  405206:	pushq  $0x4f
  40520b:	jmpq   404d00 <.plt>

0000000000405210 <elog_report_ex@plt>:
  405210:	jmpq   *0x226082(%rip)        # 62b298 <elog_report_ex>
  405216:	pushq  $0x50
  40521b:	jmpq   404d00 <.plt>

0000000000405220 <os_file_close_normal@plt>:
  405220:	jmpq   *0x22607a(%rip)        # 62b2a0 <os_file_close_normal>
  405226:	pushq  $0x51
  40522b:	jmpq   404d00 <.plt>

0000000000405230 <rfil_hdr_set_l_term_id@plt>:
  405230:	jmpq   *0x226072(%rip)        # 62b2a8 <rfil_hdr_set_l_term_id>
  405236:	pushq  $0x52
  40523b:	jmpq   404d00 <.plt>

0000000000405240 <mout_build_keyword_help_info@plt>:
  405240:	jmpq   *0x22606a(%rip)        # 62b2b0 <mout_build_keyword_help_info>
  405246:	pushq  $0x53
  40524b:	jmpq   404d00 <.plt>

0000000000405250 <rfil_hdr_get_apply_lsn_arr@plt>:
  405250:	jmpq   *0x226062(%rip)        # 62b2b8 <rfil_hdr_get_apply_lsn_arr>
  405256:	pushq  $0x54
  40525b:	jmpq   404d00 <.plt>

0000000000405260 <strtol@plt>:
  405260:	jmpq   *0x22605a(%rip)        # 62b2c0 <strtol@GLIBC_2.2.5>
  405266:	pushq  $0x55
  40526b:	jmpq   404d00 <.plt>

0000000000405270 <rfil_hdr_set_ckpt_lsn_off@plt>:
  405270:	jmpq   *0x226052(%rip)        # 62b2c8 <rfil_hdr_set_ckpt_lsn_off>
  405276:	pushq  $0x56
  40527b:	jmpq   404d00 <.plt>

0000000000405280 <os_file_write_by_offset_normal@plt>:
  405280:	jmpq   *0x22604a(%rip)        # 62b2d0 <os_file_write_by_offset_normal>
  405286:	pushq  $0x57
  40528b:	jmpq   404d00 <.plt>

0000000000405290 <os_dfs_fun_reg@plt>:
  405290:	jmpq   *0x226042(%rip)        # 62b2d8 <os_dfs_fun_reg>
  405296:	pushq  $0x58
  40529b:	jmpq   404d00 <.plt>

00000000004052a0 <dcr3_dll_get_vtd_path@plt>:
  4052a0:	jmpq   *0x22603a(%rip)        # 62b2e0 <dcr3_dll_get_vtd_path>
  4052a6:	pushq  $0x59
  4052ab:	jmpq   404d00 <.plt>

00000000004052b0 <dm_fflush@plt>:
  4052b0:	jmpq   *0x226032(%rip)        # 62b2e8 <dm_fflush>
  4052b6:	pushq  $0x5a
  4052bb:	jmpq   404d00 <.plt>

00000000004052c0 <dcr3_dll_find_group_seqno@plt>:
  4052c0:	jmpq   *0x22602a(%rip)        # 62b2f0 <dcr3_dll_find_group_seqno>
  4052c6:	pushq  $0x5b
  4052cb:	jmpq   404d00 <.plt>

00000000004052d0 <ini_read_info_low@plt>:
  4052d0:	jmpq   *0x226022(%rip)        # 62b2f8 <ini_read_info_low>
  4052d6:	pushq  $0x5c
  4052db:	jmpq   404d00 <.plt>

00000000004052e0 <utl_number_to_version@plt>:
  4052e0:	jmpq   *0x22601a(%rip)        # 62b300 <utl_number_to_version>
  4052e6:	pushq  $0x5d
  4052eb:	jmpq   404d00 <.plt>

00000000004052f0 <redo_deinit_rlog@plt>:
  4052f0:	jmpq   *0x226012(%rip)        # 62b308 <redo_deinit_rlog>
  4052f6:	pushq  $0x5e
  4052fb:	jmpq   404d00 <.plt>

0000000000405300 <vtd3_check_self_started@plt>:
  405300:	jmpq   *0x22600a(%rip)        # 62b310 <vtd3_check_self_started>
  405306:	pushq  $0x5f
  40530b:	jmpq   404d00 <.plt>

0000000000405310 <dmdcr_cfg_sys_init@plt>:
  405310:	jmpq   *0x226002(%rip)        # 62b318 <dmdcr_cfg_sys_init>
  405316:	pushq  $0x60
  40531b:	jmpq   404d00 <.plt>

0000000000405320 <fgets@plt>:
  405320:	jmpq   *0x225ffa(%rip)        # 62b320 <fgets@GLIBC_2.2.5>
  405326:	pushq  $0x61
  40532b:	jmpq   404d00 <.plt>

0000000000405330 <rfil_hdr_set_hb_seqno@plt>:
  405330:	jmpq   *0x225ff2(%rip)        # 62b328 <rfil_hdr_set_hb_seqno>
  405336:	pushq  $0x62
  40533b:	jmpq   404d00 <.plt>

0000000000405340 <os_dfs_env_deinit@plt>:
  405340:	jmpq   *0x225fea(%rip)        # 62b330 <os_dfs_env_deinit>
  405346:	pushq  $0x63
  40534b:	jmpq   404d00 <.plt>

0000000000405350 <os_file_read_by_offset@plt>:
  405350:	jmpq   *0x225fe2(%rip)        # 62b338 <os_file_read_by_offset>
  405356:	pushq  $0x64
  40535b:	jmpq   404d00 <.plt>

0000000000405360 <ini_mutex_free@plt>:
  405360:	jmpq   *0x225fda(%rip)        # 62b340 <ini_mutex_free>
  405366:	pushq  $0x65
  40536b:	jmpq   404d00 <.plt>

0000000000405370 <mout_show_help_info_with_local@plt>:
  405370:	jmpq   *0x225fd2(%rip)        # 62b348 <mout_show_help_info_with_local>
  405376:	pushq  $0x66
  40537b:	jmpq   404d00 <.plt>

0000000000405380 <os_sema2_free@plt>:
  405380:	jmpq   *0x225fca(%rip)        # 62b350 <os_sema2_free>
  405386:	pushq  $0x67
  40538b:	jmpq   404d00 <.plt>

0000000000405390 <_exit@plt>:
  405390:	jmpq   *0x225fc2(%rip)        # 62b358 <_exit@GLIBC_2.2.5>
  405396:	pushq  $0x68
  40539b:	jmpq   404d00 <.plt>

00000000004053a0 <ctl_info_flush@plt>:
  4053a0:	jmpq   *0x225fba(%rip)        # 62b360 <ctl_info_flush>
  4053a6:	pushq  $0x69
  4053ab:	jmpq   404d00 <.plt>

00000000004053b0 <redo_init_rlog@plt>:
  4053b0:	jmpq   *0x225fb2(%rip)        # 62b368 <redo_init_rlog>
  4053b6:	pushq  $0x6a
  4053bb:	jmpq   404d00 <.plt>

00000000004053c0 <rfil_hdr_set_hb_lsn@plt>:
  4053c0:	jmpq   *0x225faa(%rip)        # 62b370 <rfil_hdr_set_hb_lsn>
  4053c6:	pushq  $0x6b
  4053cb:	jmpq   404d00 <.plt>

00000000004053d0 <cfg_dll_hook_init@plt>:
  4053d0:	jmpq   *0x225fa2(%rip)        # 62b378 <cfg_dll_hook_init>
  4053d6:	pushq  $0x6c
  4053db:	jmpq   404d00 <.plt>

00000000004053e0 <dmerr_sys_init@plt>:
  4053e0:	jmpq   *0x225f9a(%rip)        # 62b380 <dmerr_sys_init>
  4053e6:	pushq  $0x6d
  4053eb:	jmpq   404d00 <.plt>

00000000004053f0 <ctl_sys_add_file@plt>:
  4053f0:	jmpq   *0x225f92(%rip)        # 62b388 <ctl_sys_add_file>
  4053f6:	pushq  $0x6e
  4053fb:	jmpq   404d00 <.plt>

0000000000405400 <os_sema2_create@plt>:
  405400:	jmpq   *0x225f8a(%rip)        # 62b390 <os_sema2_create>
  405406:	pushq  $0x6f
  40540b:	jmpq   404d00 <.plt>

0000000000405410 <aq_enable_print@plt>:
  405410:	jmpq   *0x225f82(%rip)        # 62b398 <aq_enable_print>
  405416:	pushq  $0x70
  40541b:	jmpq   404d00 <.plt>

0000000000405420 <os_mutex2_deinit@plt>:
  405420:	jmpq   *0x225f7a(%rip)        # 62b3a0 <os_mutex2_deinit>
  405426:	pushq  $0x71
  40542b:	jmpq   404d00 <.plt>

0000000000405430 <utl_analyse_para@plt>:
  405430:	jmpq   *0x225f72(%rip)        # 62b3a8 <utl_analyse_para>
  405436:	pushq  $0x72
  40543b:	jmpq   404d00 <.plt>

0000000000405440 <rfil_hdr_set_term_id@plt>:
  405440:	jmpq   *0x225f6a(%rip)        # 62b3b0 <rfil_hdr_set_term_id>
  405446:	pushq  $0x73
  40544b:	jmpq   404d00 <.plt>

0000000000405450 <rfil_hdr_set_altnd_lsn@plt>:
  405450:	jmpq   *0x225f62(%rip)        # 62b3b8 <rfil_hdr_set_altnd_lsn>
  405456:	pushq  $0x74
  40545b:	jmpq   404d00 <.plt>

0000000000405460 <ucvt_init@plt>:
  405460:	jmpq   *0x225f5a(%rip)        # 62b3c0 <ucvt_init>
  405466:	pushq  $0x75
  40546b:	jmpq   404d00 <.plt>

0000000000405470 <cyt_cache_deinit@plt>:
  405470:	jmpq   *0x225f52(%rip)        # 62b3c8 <cyt_cache_deinit>
  405476:	pushq  $0x76
  40547b:	jmpq   404d00 <.plt>

0000000000405480 <rfil_hdr_get_filid@plt>:
  405480:	jmpq   *0x225f4a(%rip)        # 62b3d0 <rfil_hdr_get_filid>
  405486:	pushq  $0x77
  40548b:	jmpq   404d00 <.plt>

0000000000405490 <cyt_sys_init@plt>:
  405490:	jmpq   *0x225f42(%rip)        # 62b3d8 <cyt_sys_init>
  405496:	pushq  $0x78
  40549b:	jmpq   404d00 <.plt>

00000000004054a0 <ini_set_value@plt>:
  4054a0:	jmpq   *0x225f3a(%rip)        # 62b3e0 <ini_set_value>
  4054a6:	pushq  $0x79
  4054ab:	jmpq   404d00 <.plt>

00000000004054b0 <__libc_start_main@plt>:
  4054b0:	jmpq   *0x225f32(%rip)        # 62b3e8 <__libc_start_main@GLIBC_2.2.5>
  4054b6:	pushq  $0x7a
  4054bb:	jmpq   404d00 <.plt>

00000000004054c0 <os_asm_fun_reg@plt>:
  4054c0:	jmpq   *0x225f2a(%rip)        # 62b3f0 <os_asm_fun_reg>
  4054c6:	pushq  $0x7b
  4054cb:	jmpq   404d00 <.plt>

00000000004054d0 <pseg_check_all_ep_status@plt>:
  4054d0:	jmpq   *0x225f22(%rip)        # 62b3f8 <pseg_check_all_ep_status>
  4054d6:	pushq  $0x7c
  4054db:	jmpq   404d00 <.plt>

00000000004054e0 <os_file_open_real@plt>:
  4054e0:	jmpq   *0x225f1a(%rip)        # 62b400 <os_file_open_real>
  4054e6:	pushq  $0x7d
  4054eb:	jmpq   404d00 <.plt>

00000000004054f0 <dmasmm_log_level_set@plt>:
  4054f0:	jmpq   *0x225f12(%rip)        # 62b408 <dmasmm_log_level_set>
  4054f6:	pushq  $0x7e
  4054fb:	jmpq   404d00 <.plt>

0000000000405500 <os_dll_hook_init@plt>:
  405500:	jmpq   *0x225f0a(%rip)        # 62b410 <os_dll_hook_init>
  405506:	pushq  $0x7f
  40550b:	jmpq   404d00 <.plt>

0000000000405510 <ctl_sys_init@plt>:
  405510:	jmpq   *0x225f02(%rip)        # 62b418 <ctl_sys_init>
  405516:	pushq  $0x80
  40551b:	jmpq   404d00 <.plt>

0000000000405520 <realpath_inner@plt>:
  405520:	jmpq   *0x225efa(%rip)        # 62b420 <realpath_inner>
  405526:	pushq  $0x81
  40552b:	jmpq   404d00 <.plt>

0000000000405530 <dcr3_dll_group_get_ok_ep_arr_ex@plt>:
  405530:	jmpq   *0x225ef2(%rip)        # 62b428 <dcr3_dll_group_get_ok_ep_arr_ex>
  405536:	pushq  $0x82
  40553b:	jmpq   404d00 <.plt>

Disassembly of section .plt.got:

0000000000405540 <.plt.got>:
  405540:	jmpq   *0x22593a(%rip)        # 62ae80 <os_file_is_exist>
  405546:	xchg   %ax,%ax
  405548:	jmpq   *0x225a92(%rip)        # 62afe0 <os_dir_is_exist>
  40554e:	xchg   %ax,%ax
  405550:	jmpq   *0x225a92(%rip)        # 62afe8 <__gmon_start__>
  405556:	xchg   %ax,%ax

Disassembly of section .text:

0000000000405560 <main>:
  405560:	push   %r15
  405562:	xor    %eax,%eax
  405564:	push   %r14
  405566:	push   %r13
  405568:	push   %r12
  40556a:	mov    %rsi,%r12
  40556d:	push   %rbp
  40556e:	mov    %edi,%ebp
  405570:	push   %rbx
  405571:	sub    $0xdf8,%rsp
  405578:	lea    0x8a0(%rsp),%rbx
  405580:	lea    0x480(%rsp),%r14
  405588:	callq  405410 <aq_enable_print@plt>
  40558d:	lea    0x8(%rbx),%r8
  405591:	xor    %eax,%eax
  405593:	mov    $0x31,%ecx
  405598:	lea    0x190(%rbx),%rdx
  40559f:	mov    %rbx,%r13
  4055a2:	movl   $0xffffffff,0x8a0(%rsp)
  4055ad:	mov    %r8,%rdi
  4055b0:	sar    $0x20,%r13
  4055b4:	movl   $0x0,0xdb0(%rsp)
  4055bf:	rep stos %rax,%es:(%rdi)
  4055c2:	mov    %rdx,%rdi
  4055c5:	xor    %ebx,%r13d
  4055c8:	movq   $0x0,0xdb8(%rsp)
  4055d4:	movq   $0x0,0xdc0(%rsp)
  4055e0:	movq   $0x0,0xdc8(%rsp)
  4055ec:	movq   $0x0,0xdd0(%rsp)
  4055f8:	movq   $0x0,0xdd8(%rsp)
  405604:	movq   $0x0,0xde0(%rsp)
  405610:	mov    $0x20,%cl
  405612:	rep stos %rax,%es:(%rdi)
  405615:	xor    %edi,%edi
  405617:	movq   $0x1,0x8e8(%rsp)
  405623:	callq  405030 <time@plt>
  405628:	mov    %r13d,%edi
  40562b:	xor    %eax,%edi
  40562d:	callq  405060 <srand@plt>
  405632:	callq  404e80 <os_thread_self_id@plt>
  405637:	mov    %eax,0x8a0(%rsp)
  40563e:	xor    %eax,%eax
  405640:	callq  404d10 <os_mutex2_init@plt>
  405645:	lea    0xb454(%rip),%rsi        # 410aa0 <__dso_handle+0xed8>
  40564c:	lea    0xaf4e(%rip),%rdx        # 4105a1 <__dso_handle+0x9d9>
  405653:	mov    $0x4000000,%r9d
  405659:	mov    $0x10000,%r8d
  40565f:	mov    $0x10000,%ecx
  405664:	mov    %rbx,%rdi
  405667:	mov    %rsi,0x18(%rsp)
  40566c:	movl   $0x1242,0x20(%rsp)
  405674:	xor    %esi,%esi
  405676:	movq   $0x0,0x10(%rsp)
  40567f:	movl   $0x0,0x8(%rsp)
  405687:	movl   $0x1,(%rsp)
  40568e:	callq  404dc0 <rt_memobj_mem2_pool_create_low@plt>
  405693:	mov    0x225946(%rip),%r10        # 62afe0 <os_dir_is_exist>
  40569a:	mov    0x2257df(%rip),%r9        # 62ae80 <os_file_is_exist>
  4056a1:	xor    %r8d,%r8d
  4056a4:	xor    %ecx,%ecx
  4056a6:	xor    %edx,%edx
  4056a8:	xor    %esi,%esi
  4056aa:	xor    %edi,%edi
  4056ac:	movq   $0x0,0xc8(%rsp)
  4056b8:	movq   $0x0,0xc0(%rsp)
  4056c4:	mov    %r10,0x8(%rsp)
  4056c9:	mov    %r9,0x10(%rsp)
  4056ce:	xor    %r9d,%r9d
  4056d1:	movq   $0x0,0xb8(%rsp)
  4056dd:	movq   $0x0,0xb0(%rsp)
  4056e9:	movq   $0x0,0xa8(%rsp)
  4056f5:	movq   $0x0,0xa0(%rsp)
  405701:	movq   $0x0,0x98(%rsp)
  40570d:	movq   $0x0,0x90(%rsp)
  405719:	movq   $0x0,0x88(%rsp)
  405725:	movq   $0x0,0x80(%rsp)
  405731:	movq   $0x0,0x78(%rsp)
  40573a:	movq   $0x0,0x70(%rsp)
  405743:	movq   $0x0,0x68(%rsp)
  40574c:	movq   $0x0,0x60(%rsp)
  405755:	movq   $0x0,0x58(%rsp)
  40575e:	movq   $0x0,0x50(%rsp)
  405767:	movq   $0x0,0x48(%rsp)
  405770:	movq   $0x0,0x40(%rsp)
  405779:	movq   $0x0,0x38(%rsp)
  405782:	movq   $0x0,0x30(%rsp)
  40578b:	movq   $0x0,0x28(%rsp)
  405794:	movq   $0x0,0x20(%rsp)
  40579d:	movq   $0x0,0x18(%rsp)
  4057a6:	movq   $0x0,(%rsp)
  4057ae:	mov    %rax,0x8e0(%rsp)
  4057b6:	callq  4053d0 <cfg_dll_hook_init@plt>
  4057bb:	movq   $0x0,0x348(%rsp)
  4057c7:	movq   $0x0,0x340(%rsp)
  4057d3:	xor    %ecx,%ecx
  4057d5:	movq   $0x0,0x338(%rsp)
  4057e1:	movq   $0x0,0x330(%rsp)
  4057ed:	xor    %edx,%edx
  4057ef:	movq   $0x0,0x328(%rsp)
  4057fb:	movq   $0x0,0x320(%rsp)
  405807:	xor    %esi,%esi
  405809:	movq   $0x0,0x318(%rsp)
  405815:	movq   $0x0,0x310(%rsp)
  405821:	xor    %edi,%edi
  405823:	movq   $0x0,0x308(%rsp)
  40582f:	movq   $0x0,0x300(%rsp)
  40583b:	movq   $0x0,0x2f8(%rsp)
  405847:	movq   $0x0,0x2f0(%rsp)
  405853:	movq   $0x0,0x2e8(%rsp)
  40585f:	movq   $0x0,0x2e0(%rsp)
  40586b:	movq   $0x0,0x2d8(%rsp)
  405877:	movq   $0x0,0x2d0(%rsp)
  405883:	movq   $0x0,0x2c8(%rsp)
  40588f:	movq   $0x0,0x2c0(%rsp)
  40589b:	movq   $0x0,0x2b8(%rsp)
  4058a7:	movq   $0x0,0x2b0(%rsp)
  4058b3:	movq   $0x0,0x2a8(%rsp)
  4058bf:	movq   $0x0,0x2a0(%rsp)
  4058cb:	movq   $0x0,0x298(%rsp)
  4058d7:	movq   $0x0,0x290(%rsp)
  4058e3:	movq   $0x0,0x288(%rsp)
  4058ef:	movq   $0x0,0x280(%rsp)
  4058fb:	movq   $0x0,0x278(%rsp)
  405907:	movq   $0x0,0x270(%rsp)
  405913:	movq   $0x0,0x268(%rsp)
  40591f:	movq   $0x0,0x260(%rsp)
  40592b:	movq   $0x0,0x258(%rsp)
  405937:	movq   $0x0,0x250(%rsp)
  405943:	movq   $0x0,0x248(%rsp)
  40594f:	movq   $0x0,0x240(%rsp)
  40595b:	movq   $0x0,0x238(%rsp)
  405967:	movq   $0x0,0x230(%rsp)
  405973:	movq   $0x0,0x228(%rsp)
  40597f:	movq   $0x0,0x220(%rsp)
  40598b:	movq   $0x0,0x218(%rsp)
  405997:	movq   $0x0,0x210(%rsp)
  4059a3:	movq   $0x0,0x208(%rsp)
  4059af:	movq   $0x0,0x200(%rsp)
  4059bb:	movq   $0x0,0x1f8(%rsp)
  4059c7:	movq   $0x0,0x1f0(%rsp)
  4059d3:	movq   $0x0,0x1e8(%rsp)
  4059df:	movq   $0x0,0x1e0(%rsp)
  4059eb:	movq   $0x0,0x1d8(%rsp)
  4059f7:	movq   $0x0,0x1d0(%rsp)
  405a03:	movq   $0x0,0x1c8(%rsp)
  405a0f:	movq   $0x0,0x1c0(%rsp)
  405a1b:	movq   $0x0,0x1b8(%rsp)
  405a27:	movq   $0x0,0x1b0(%rsp)
  405a33:	movq   $0x0,0x1a8(%rsp)
  405a3f:	movq   $0x0,0x1a0(%rsp)
  405a4b:	movq   $0x0,0x198(%rsp)
  405a57:	movq   $0x0,0x190(%rsp)
  405a63:	movq   $0x0,0x188(%rsp)
  405a6f:	movq   $0x0,0x180(%rsp)
  405a7b:	movq   $0x0,0x178(%rsp)
  405a87:	movq   $0x0,0x170(%rsp)
  405a93:	movq   $0x0,0x168(%rsp)
  405a9f:	movq   $0x0,0x160(%rsp)
  405aab:	movq   $0x0,0x158(%rsp)
  405ab7:	movq   $0x0,0x150(%rsp)
  405ac3:	movq   $0x0,0x148(%rsp)
  405acf:	movq   $0x0,0x140(%rsp)
  405adb:	movq   $0x0,0x138(%rsp)
  405ae7:	movq   $0x0,0x130(%rsp)
  405af3:	movq   $0x0,0x128(%rsp)
  405aff:	movq   $0x0,0x120(%rsp)
  405b0b:	movq   $0x0,0x118(%rsp)
  405b17:	movq   $0x0,0x110(%rsp)
  405b23:	movq   $0x0,0x108(%rsp)
  405b2f:	movq   $0x0,0x100(%rsp)
  405b3b:	movq   $0x0,0xf8(%rsp)
  405b47:	movq   $0x0,0xf0(%rsp)
  405b53:	movq   $0x0,0xe8(%rsp)
  405b5f:	movq   $0x0,0xe0(%rsp)
  405b6b:	movq   $0x0,0xd8(%rsp)
  405b77:	movq   $0x0,0xd0(%rsp)
  405b83:	movq   $0x0,0xc8(%rsp)
  405b8f:	movq   $0x0,0xc0(%rsp)
  405b9b:	movq   $0x0,0xb8(%rsp)
  405ba7:	movq   $0x0,0xb0(%rsp)
  405bb3:	movq   $0x0,0xa8(%rsp)
  405bbf:	movq   $0x0,0xa0(%rsp)
  405bcb:	movq   $0x0,0x98(%rsp)
  405bd7:	movq   $0x0,0x90(%rsp)
  405be3:	movq   $0x0,0x88(%rsp)
  405bef:	movq   $0x0,0x80(%rsp)
  405bfb:	movq   $0x0,0x78(%rsp)
  405c04:	movq   $0x0,0x70(%rsp)
  405c0d:	movq   $0x0,0x68(%rsp)
  405c16:	movq   $0x0,0x60(%rsp)
  405c1f:	movq   $0x0,0x58(%rsp)
  405c28:	movq   $0x0,0x50(%rsp)
  405c31:	movq   $0x0,0x48(%rsp)
  405c3a:	movq   $0x0,0x40(%rsp)
  405c43:	movq   $0x0,0x38(%rsp)
  405c4c:	movq   $0x0,0x30(%rsp)
  405c55:	movq   $0x0,0x28(%rsp)
  405c5e:	movq   $0x0,0x20(%rsp)
  405c67:	mov    0x2251da(%rip),%r11        # 62ae48 <ckpt2_generate>
  405c6e:	mov    0x2252ab(%rip),%r9        # 62af20 <ckpt2_destroy>
  405c75:	mov    0x2252b4(%rip),%r8        # 62af30 <ckpt2_init>
  405c7c:	movq   $0x0,0x18(%rsp)
  405c85:	movq   $0x0,0x10(%rsp)
  405c8e:	movq   $0x0,0x8(%rsp)
  405c97:	mov    %r11,(%rsp)
  405c9b:	callq  405150 <rlog_dll_hook_init@plt>
  405ca0:	lea    0x228579(%rip),%rsi        # 62e220 <g_local_langid>
  405ca7:	lea    0x228576(%rip),%rdi        # 62e224 <g_local_coding>
  405cae:	callq  404d50 <mout_get_local_code@plt>
  405cb3:	xor    %eax,%eax
  405cb5:	callq  405460 <ucvt_init@plt>
  405cba:	lea    0x22579f(%rip),%rdi        # 62b460 <g_dmmdf_para_array>
  405cc1:	mov    $0x200,%r9d
  405cc7:	mov    %r14,%r8
  405cca:	mov    %r12,%rcx
  405ccd:	mov    %ebp,%edx
  405ccf:	mov    $0x9,%esi
  405cd4:	callq  405430 <utl_analyse_para@plt>
  405cd9:	test   %eax,%eax
  405cdb:	js     40643d <main+0xedd>
  405ce1:	xor    %eax,%eax
  405ce3:	callq  40ce30 <mdf_para_check>
  405ce8:	lea    0xa6bb(%rip),%rsi        # 4103aa <__dso_handle+0x7e2>
  405cef:	lea    0xa6b7(%rip),%rdi        # 4103ad <__dso_handle+0x7e5>
  405cf6:	xor    %eax,%eax
  405cf8:	callq  405180 <aq_printf_inner@plt>
  405cfd:	lea    0x22855c(%rip),%rbp        # 62e260 <g_dmmdf_para>
  405d04:	lea    0x228a95(%rip),%rdi        # 62e7a0 <fil_path>
  405d0b:	lea    0x11c(%rbp),%rsi
  405d12:	callq  405040 <strcpy@plt>
  405d17:	mov    0x4(%rbp),%r8d
  405d1b:	mov    0x2251c6(%rip),%rax        # 62aee8 <dmthd_cpu_cfg_find_seq_next>
  405d22:	xor    %r9d,%r9d
  405d25:	mov    0x22529c(%rip),%rcx        # 62afc8 <sys_check_thread_pause>
  405d2c:	mov    0x2251f5(%rip),%rdx        # 62af28 <hash_table_free_from_os>
  405d33:	xor    %esi,%esi
  405d35:	mov    0x2251b4(%rip),%rdi        # 62aef0 <hash_create_from_os>
  405d3c:	lea    0x228855(%rip),%r12        # 62e598 <type>
  405d43:	mov    %r8d,(%r12)
  405d47:	mov    %rax,0x30(%rsp)
  405d4c:	xor    %r8d,%r8d
  405d4f:	mov    %rcx,0x28(%rsp)
  405d54:	mov    %rdx,0x20(%rsp)
  405d59:	xor    %ecx,%ecx
  405d5b:	xor    %edx,%edx
  405d5d:	mov    %rdi,0x18(%rsp)
  405d62:	movq   $0x0,0x38(%rsp)
  405d6b:	xor    %edi,%edi
  405d6d:	movq   $0x0,0x10(%rsp)
  405d76:	movq   $0x0,0x8(%rsp)
  405d7f:	movq   $0x0,(%rsp)
  405d87:	callq  405500 <os_dll_hook_init@plt>
  405d8c:	mov    0x225175(%rip),%r13        # 62af08 <dmasmm_path_is_valid>
  405d93:	xor    %r9d,%r9d
  405d96:	xor    %r8d,%r8d
  405d99:	xor    %ecx,%ecx
  405d9b:	xor    %edx,%edx
  405d9d:	xor    %esi,%esi
  405d9f:	xor    %edi,%edi
  405da1:	movq   $0x0,0x148(%rsp)
  405dad:	movq   $0x0,0x140(%rsp)
  405db9:	mov    %r13,0xd8(%rsp)
  405dc1:	movq   $0x0,0x138(%rsp)
  405dcd:	movq   $0x0,0x130(%rsp)
  405dd9:	movq   $0x0,0x128(%rsp)
  405de5:	movq   $0x0,0x120(%rsp)
  405df1:	movq   $0x0,0x118(%rsp)
  405dfd:	movq   $0x0,0x110(%rsp)
  405e09:	movq   $0x0,0x108(%rsp)
  405e15:	movq   $0x0,0x100(%rsp)
  405e21:	movq   $0x0,0xf8(%rsp)
  405e2d:	movq   $0x0,0xf0(%rsp)
  405e39:	movq   $0x0,0xe8(%rsp)
  405e45:	movq   $0x0,0xe0(%rsp)
  405e51:	movq   $0x0,0xd0(%rsp)
  405e5d:	movq   $0x0,0xc8(%rsp)
  405e69:	movq   $0x0,0xc0(%rsp)
  405e75:	movq   $0x0,0xb8(%rsp)
  405e81:	movq   $0x0,0xb0(%rsp)
  405e8d:	movq   $0x0,0xa8(%rsp)
  405e99:	movq   $0x0,0xa0(%rsp)
  405ea5:	movq   $0x0,0x98(%rsp)
  405eb1:	movq   $0x0,0x90(%rsp)
  405ebd:	movq   $0x0,0x88(%rsp)
  405ec9:	movq   $0x0,0x80(%rsp)
  405ed5:	movq   $0x0,0x78(%rsp)
  405ede:	movq   $0x0,0x70(%rsp)
  405ee7:	movq   $0x0,0x68(%rsp)
  405ef0:	movq   $0x0,0x60(%rsp)
  405ef9:	movq   $0x0,0x58(%rsp)
  405f02:	movq   $0x0,0x50(%rsp)
  405f0b:	movq   $0x0,0x48(%rsp)
  405f14:	movq   $0x0,0x40(%rsp)
  405f1d:	movq   $0x0,0x38(%rsp)
  405f26:	movq   $0x0,0x30(%rsp)
  405f2f:	movq   $0x0,0x28(%rsp)
  405f38:	movq   $0x0,0x20(%rsp)
  405f41:	movq   $0x0,0x18(%rsp)
  405f4a:	movq   $0x0,0x10(%rsp)
  405f53:	movq   $0x0,0x8(%rsp)
  405f5c:	movq   $0x0,(%rsp)
  405f64:	callq  4054c0 <os_asm_fun_reg@plt>
  405f69:	mov    0x225000(%rip),%rsi        # 62af70 <dfs_adjust_ep_lsn>
  405f70:	mov    0x224f41(%rip),%r9        # 62aeb8 <dfs_write_log_wait>
  405f77:	mov    0x224eda(%rip),%r10        # 62ae58 <dfs_write_log_async>
  405f7e:	mov    0x224f23(%rip),%r11        # 62aea8 <dfs_reset_res_info>
  405f85:	mov    0x224f3c(%rip),%r14        # 62aec8 <dfs_reg_res_info>
  405f8c:	mov    0x22505d(%rip),%r15        # 62aff0 <dfs_set_sys_attr>
  405f93:	mov    0x224fee(%rip),%r8        # 62af88 <dfs_read_for_multi_page_get>
  405f9a:	mov    0x224f2f(%rip),%rax        # 62aed0 <dfs_read_for_hfs>
  405fa1:	mov    0x224f58(%rip),%rcx        # 62af00 <dfs_flush_ep>
  405fa8:	mov    0x224fe9(%rip),%rdx        # 62af98 <dfs_recover>
  405faf:	mov    0x224e9a(%rip),%rdi        # 62ae50 <dfs_restore>
  405fb6:	mov    0x224f1b(%rip),%r13        # 62aed8 <dfs_check_log_from_drs_low>
  405fbd:	mov    %rsi,0x170(%rsp)
  405fc5:	mov    %r9,0x168(%rsp)
  405fcd:	mov    0x224e9c(%rip),%rsi        # 62ae70 <dfs_read_log_from_drs>
  405fd4:	mov    0x224fa5(%rip),%r9        # 62af80 <dfs_get_ep_no>
  405fdb:	mov    %r10,0x160(%rsp)
  405fe3:	mov    %r11,0x158(%rsp)
  405feb:	mov    0x224f1e(%rip),%r10        # 62af10 <dfs_bulk_read>
  405ff2:	mov    0x224fbf(%rip),%r11        # 62afb8 <dfs_add_dbf_map>
  405ff9:	mov    %r14,0x150(%rsp)
  406001:	mov    0x224e30(%rip),%r14        # 62ae38 <dfs_add_db>
  406008:	mov    %r15,0x148(%rsp)
  406010:	mov    %r8,0x140(%rsp)
  406018:	mov    %rax,0x138(%rsp)
  406020:	mov    %rcx,0x130(%rsp)
  406028:	mov    %rdx,0x128(%rsp)
  406030:	mov    %rdi,0x120(%rsp)
  406038:	mov    %r13,0x118(%rsp)
  406040:	mov    %rsi,0x110(%rsp)
  406048:	mov    %r9,0x108(%rsp)
  406050:	mov    %r10,0x100(%rsp)
  406058:	mov    %r11,0xf8(%rsp)
  406060:	mov    %r14,0xf0(%rsp)
  406068:	mov    0x224dc1(%rip),%r15        # 62ae30 <dfs_mv>
  40606f:	mov    0x224e3a(%rip),%r8        # 62aeb0 <dfs_path_is_valid>
  406076:	mov    0x224e63(%rip),%r10        # 62aee0 <dfs_dir_get_first_file>
  40607d:	mov    0x224f3c(%rip),%r11        # 62afc0 <dfs_mkdir>
  406084:	mov    0x224ed5(%rip),%rax        # 62af60 <dfs_flush>
  40608b:	mov    0x224f1e(%rip),%rcx        # 62afb0 <dfs_file_is_exist>
  406092:	mov    0x224e7f(%rip),%rdx        # 62af18 <dfs_file_get_info>
  406099:	mov    0x224e00(%rip),%rdi        # 62aea0 <dfs_dhandle_check>
  4060a0:	mov    0x224e99(%rip),%rsi        # 62af40 <dfs_dir_is_empty>
  4060a7:	mov    0x224dda(%rip),%r9        # 62ae88 <dfs_dir_get_next_file>
  4060ae:	mov    %r15,0xd8(%rsp)
  4060b6:	mov    %r8,0xc8(%rsp)
  4060be:	mov    0x224f13(%rip),%r13        # 62afd8 <dfs_dir_close>
  4060c5:	mov    0x224d94(%rip),%r14        # 62ae60 <dfs_file_get_info_by_handle>
  4060cc:	mov    0x224ed5(%rip),%r15        # 62afa8 <dfs_truncate_file>
  4060d3:	mov    0x224db6(%rip),%r8        # 62ae90 <dfs_rm>
  4060da:	mov    %r10,0x80(%rsp)
  4060e2:	mov    %r11,0x78(%rsp)
  4060e7:	mov    %rax,0xb8(%rsp)
  4060ef:	mov    %rcx,0xb0(%rsp)
  4060f7:	mov    %rdx,0xa8(%rsp)
  4060ff:	mov    %rdi,0xa0(%rsp)
  406107:	mov    %rsi,0x90(%rsp)
  40610f:	mov    %r9,0x88(%rsp)
  406117:	movq   $0x0,0xe8(%rsp)
  406123:	movq   $0x0,0xe0(%rsp)
  40612f:	movq   $0x0,0xd0(%rsp)
  40613b:	movq   $0x0,0xc0(%rsp)
  406147:	mov    %r13,0x98(%rsp)
  40614f:	movq   $0x0,0x70(%rsp)
  406158:	movq   $0x0,0x68(%rsp)
  406161:	mov    %r14,0x60(%rsp)
  406166:	movq   $0x0,0x58(%rsp)
  40616f:	mov    %r15,0x50(%rsp)
  406174:	mov    %r8,0x48(%rsp)
  406179:	mov    0x224de8(%rip),%rcx        # 62af68 <dfs_write>
  406180:	mov    0x224e71(%rip),%rdx        # 62aff8 <dfs_extend_file>
  406187:	mov    0x224d32(%rip),%rdi        # 62aec0 <dfs_close>
  40618e:	mov    0x224dc3(%rip),%rax        # 62af58 <dfs_read>
  406195:	mov    0x224d9c(%rip),%r9        # 62af38 <dfs_open>
  40619c:	mov    %rcx,0x28(%rsp)
  4061a1:	mov    %rcx,0x18(%rsp)
  4061a6:	mov    %rdx,0x8(%rsp)
  4061ab:	mov    %rdi,(%rsp)
  4061af:	mov    0x224d42(%rip),%r8        # 62aef8 <dfs_create_file>
  4061b6:	mov    0x224dd3(%rip),%rcx        # 62af90 <dfs_connect>
  4061bd:	mov    0x224cd4(%rip),%rdx        # 62ae98 <dfs_disconnect>
  4061c4:	mov    0x224cad(%rip),%rsi        # 62ae78 <dfs_sys_init>
  4061cb:	mov    0x224c96(%rip),%rdi        # 62ae68 <dfs_sys_deinit>
  4061d2:	mov    %rax,0x20(%rsp)
  4061d7:	mov    %rax,0x10(%rsp)
  4061dc:	movq   $0x0,0x40(%rsp)
  4061e5:	movq   $0x0,0x38(%rsp)
  4061ee:	movq   $0x0,0x30(%rsp)
  4061f7:	callq  405290 <os_dfs_fun_reg@plt>
  4061fc:	xor    %eax,%eax
  4061fe:	callq  404d10 <os_mutex2_init@plt>
  406203:	cmpb   $0x0,0x21d(%rbp)
  40620a:	jne    406288 <main+0xd28>
  40620c:	mov    %rbx,%rdi
  40620f:	callq  40fb00 <mdf_load_cyt>
  406214:	test   %eax,%eax
  406216:	js     406276 <main+0xd16>
  406218:	cmpl   $0x6,(%r12)
  40621d:	ja     406268 <main+0xd08>
  40621f:	mov    (%r12),%r12d
  406223:	lea    0x22fb6(%rip),%r10        # 4291e0 <__dso_handle+0x19618>
  40622a:	movslq (%r10,%r12,4),%r11
  40622e:	add    %r11,%r10
  406231:	jmpq   *%r10
  406234:	mov    0x320(%rbp),%esi
  40623a:	mov    %rbx,%rdi
  40623d:	callq  40e570 <mdf_degrade_rlog>
  406242:	test   %eax,%eax
  406244:	js     406481 <main+0xf21>
  40624a:	mov    0x224bef(%rip),%rcx        # 62ae40 <stdout@GLIBC_2.2.5>
  406251:	lea    0xb6c0(%rip),%rsi        # 411918 <__dso_handle+0x1d50>
  406258:	xor    %eax,%eax
  40625a:	mov    (%rcx),%rdi
  40625d:	callq  405000 <aq_fprintf_inner@plt>
  406262:	nopw   0x0(%rax,%rax,1)
  406268:	xor    %eax,%eax
  40626a:	callq  405340 <os_dfs_env_deinit@plt>
  40626f:	xor    %eax,%eax
  406271:	callq  405420 <os_mutex2_deinit@plt>
  406276:	add    $0xdf8,%rsp
  40627d:	pop    %rbx
  40627e:	pop    %rbp
  40627f:	pop    %r12
  406281:	pop    %r13
  406283:	pop    %r14
  406285:	pop    %r15
  406287:	retq   
  406288:	lea    0x21d(%rbp),%rsi
  40628f:	mov    %rbx,%rdi
  406292:	callq  405310 <dmdcr_cfg_sys_init@plt>
  406297:	test   %eax,%eax
  406299:	js     40620c <main+0xcac>
  40629f:	xor    %eax,%eax
  4062a1:	movl   $0x0,0x368(%rsp)
  4062ac:	movl   $0x200,0x36c(%rsp)
  4062b7:	callq  405460 <ucvt_init@plt>
  4062bc:	xor    %esi,%esi
  4062be:	xor    %edi,%edi
  4062c0:	callq  4053e0 <dmerr_sys_init@plt>
  4062c5:	xor    %eax,%eax
  4062c7:	callq  4051f0 <dmdcr_cfg_sys_get@plt>
  4062cc:	test   %rax,%rax
  4062cf:	mov    %rax,%r15
  4062d2:	je     40620c <main+0xcac>
  4062d8:	lea    0x36c(%rsp),%r14
  4062e0:	lea    0x690(%rsp),%r13
  4062e8:	xor    %edx,%edx
  4062ea:	mov    $0xffff,%ecx
  4062ef:	mov    %rax,%rsi
  4062f2:	mov    %rbx,%rdi
  4062f5:	mov    %r14,%r9
  4062f8:	mov    %r13,%r8
  4062fb:	callq  405090 <dcr3_sys_init@plt>
  406300:	test   %eax,%eax
  406302:	js     40620c <main+0xcac>
  406308:	movzbl 0x344(%r15),%edx
  406310:	lea    0x370(%rsp),%rsi
  406318:	lea    0x368(%rsp),%rcx
  406320:	lea    0x366(%rsp),%r9
  406328:	mov    %r14,0x8(%rsp)
  40632d:	mov    %r13,(%rsp)
  406331:	mov    %rsi,0x358(%rsp)
  406339:	mov    %rsi,%r8
  40633c:	mov    %rbx,%rdi
  40633f:	mov    %r15,%rsi
  406342:	callq  405110 <cfg_get_asm_host_from_dcr@plt>
  406347:	test   %eax,%eax
  406349:	js     40620c <main+0xcac>
  40634f:	cmpl   $0x1,0x368(%rsp)
  406357:	jne    40620c <main+0xcac>
  40635d:	xor    %eax,%eax
  40635f:	callq  4051b0 <dcr3_sys_get_ver@plt>
  406364:	mov    0x224c65(%rip),%r9        # 62afd0 <dmasmm_sys_init>
  40636b:	movzwl 0x366(%rsp),%esi
  406373:	or     $0xffffffff,%edx
  406376:	mov    0x358(%rsp),%rdi
  40637e:	mov    %eax,%r8d
  406381:	mov    $0x1,%ecx
  406386:	mov    %r14,0x10(%rsp)
  40638b:	mov    %r13,0x8(%rsp)
  406390:	mov    %r9,(%rsp)
  406394:	mov    0x224bdd(%rip),%r9        # 62af78 <dmasm_sys_init>
  40639b:	callq  404fb0 <os_asm_env_init@plt>
  4063a0:	xor    %eax,%eax
  4063a2:	callq  4051b0 <dcr3_sys_get_ver@plt>
  4063a7:	cmp    $0x3000,%eax
  4063ac:	jbe    40620c <main+0xcac>
  4063b2:	mov    0x770(%r15),%edi
  4063b9:	callq  4054f0 <dmasmm_log_level_set@plt>
  4063be:	jmpq   40620c <main+0xcac>
  4063c3:	xor    %eax,%eax
  4063c5:	callq  40bac0 <dbf_process>
  4063ca:	nopw   0x0(%rax,%rax,1)
  4063d0:	jmpq   406268 <main+0xd08>
  4063d5:	xor    %eax,%eax
  4063d7:	callq  4075b0 <rlog_process>
  4063dc:	nopl   0x0(%rax)
  4063e0:	jmpq   406268 <main+0xd08>
  4063e5:	mov    0x320(%rbp),%esi
  4063eb:	mov    %rbx,%rdi
  4063ee:	callq  40f200 <mdf_db_version>
  4063f3:	jmpq   406268 <main+0xd08>
  4063f8:	mov    %rbx,%rdi
  4063fb:	callq  40ea50 <mdf_upgrade_pseg_mgr_stat>
  406400:	test   %eax,%eax
  406402:	js     406464 <main+0xf04>
  406404:	mov    0x224a35(%rip),%rbp        # 62ae40 <stdout@GLIBC_2.2.5>
  40640b:	lea    0xa1cd(%rip),%rsi        # 4105df <__dso_handle+0xa17>
  406412:	xor    %eax,%eax
  406414:	mov    0x0(%rbp),%rdi
  406418:	callq  405000 <aq_fprintf_inner@plt>
  40641d:	jmpq   406268 <main+0xd08>
  406422:	mov    %rbx,%rdi
  406425:	callq  40f890 <mdf_update_db_magic>
  40642a:	mov    %eax,%ebx
  40642c:	xor    %eax,%eax
  40642e:	callq  405340 <os_dfs_env_deinit@plt>
  406433:	mov    %ebx,%eax
  406435:	sar    $0x1f,%eax
  406438:	jmpq   406276 <main+0xd16>
  40643d:	mov    0x224b5c(%rip),%r15        # 62afa0 <stderr@GLIBC_2.2.5>
  406444:	mov    %r14,%rsi
  406447:	xor    %eax,%eax
  406449:	mov    (%r15),%rdi
  40644c:	callq  405000 <aq_fprintf_inner@plt>
  406451:	xor    %eax,%eax
  406453:	callq  40c600 <db_dbf_help_info>
  406458:	xor    %eax,%eax
  40645a:	callq  406590 <db_mdf_exit>
  40645f:	jmpq   405ce1 <main+0x781>
  406464:	mov    0x224b35(%rip),%r8        # 62afa0 <stderr@GLIBC_2.2.5>
  40646b:	lea    0xa153(%rip),%rsi        # 4105c5 <__dso_handle+0x9fd>
  406472:	xor    %eax,%eax
  406474:	mov    (%r8),%rdi
  406477:	callq  405000 <aq_fprintf_inner@plt>
  40647c:	jmpq   406268 <main+0xd08>
  406481:	mov    0x224b18(%rip),%rax        # 62afa0 <stderr@GLIBC_2.2.5>
  406488:	lea    0xa118(%rip),%rsi        # 4105a7 <__dso_handle+0x9df>
  40648f:	mov    (%rax),%rdi
  406492:	xor    %eax,%eax
  406494:	callq  405000 <aq_fprintf_inner@plt>
  406499:	jmpq   406268 <main+0xd08>

000000000040649e <_start>:
  40649e:	xor    %ebp,%ebp
  4064a0:	mov    %rdx,%r9
  4064a3:	pop    %rsi
  4064a4:	mov    %rsp,%rdx
  4064a7:	and    $0xfffffffffffffff0,%rsp
  4064ab:	push   %rax
  4064ac:	push   %rsp
  4064ad:	mov    $0x40fbb0,%r8
  4064b4:	mov    $0x40fb40,%rcx
  4064bb:	mov    $0x405560,%rdi
  4064c2:	callq  4054b0 <__libc_start_main@plt>
  4064c7:	hlt    
  4064c8:	nopl   0x0(%rax,%rax,1)

00000000004064d0 <deregister_tm_clones>:
  4064d0:	mov    $0x62c85f,%eax
  4064d5:	push   %rbp
  4064d6:	sub    $0x62c858,%rax
  4064dc:	cmp    $0xe,%rax
  4064e0:	mov    %rsp,%rbp
  4064e3:	ja     4064e7 <deregister_tm_clones+0x17>
  4064e5:	pop    %rbp
  4064e6:	retq   
  4064e7:	mov    $0x0,%eax
  4064ec:	test   %rax,%rax
  4064ef:	je     4064e5 <deregister_tm_clones+0x15>
  4064f1:	pop    %rbp
  4064f2:	mov    $0x62c858,%edi
  4064f7:	jmpq   *%rax
  4064f9:	nopl   0x0(%rax)

0000000000406500 <register_tm_clones>:
  406500:	mov    $0x62c858,%eax
  406505:	push   %rbp
  406506:	sub    $0x62c858,%rax
  40650c:	sar    $0x3,%rax
  406510:	mov    %rsp,%rbp
  406513:	mov    %rax,%rdx
  406516:	shr    $0x3f,%rdx
  40651a:	add    %rdx,%rax
  40651d:	sar    %rax
  406520:	jne    406524 <register_tm_clones+0x24>
  406522:	pop    %rbp
  406523:	retq   
  406524:	mov    $0x0,%edx
  406529:	test   %rdx,%rdx
  40652c:	je     406522 <register_tm_clones+0x22>
  40652e:	pop    %rbp
  40652f:	mov    %rax,%rsi
  406532:	mov    $0x62c858,%edi
  406537:	jmpq   *%rdx
  406539:	nopl   0x0(%rax)

0000000000406540 <__do_global_dtors_aux>:
  406540:	cmpb   $0x0,0x226319(%rip)        # 62c860 <completed.6355>
  406547:	jne    40655a <__do_global_dtors_aux+0x1a>
  406549:	push   %rbp
  40654a:	mov    %rsp,%rbp
  40654d:	callq  4064d0 <deregister_tm_clones>
  406552:	pop    %rbp
  406553:	movb   $0x1,0x226306(%rip)        # 62c860 <completed.6355>
  40655a:	repz retq 
  40655c:	nopl   0x0(%rax)

0000000000406560 <frame_dummy>:
  406560:	cmpq   $0x0,0x224500(%rip)        # 62aa68 <__JCR_END__>
  406568:	je     406588 <frame_dummy+0x28>
  40656a:	mov    $0x0,%eax
  40656f:	test   %rax,%rax
  406572:	je     406588 <frame_dummy+0x28>
  406574:	push   %rbp
  406575:	mov    $0x62aa68,%edi
  40657a:	mov    %rsp,%rbp
  40657d:	callq  *%rax
  40657f:	pop    %rbp
  406580:	jmpq   406500 <register_tm_clones>
  406585:	nopl   (%rax)
  406588:	jmpq   406500 <register_tm_clones>
  40658d:	nopl   (%rax)

0000000000406590 <db_mdf_exit>:
  406590:	sub    $0x8,%rsp
  406594:	lea    0x224ea9(%rip),%rax        # 62b444 <file>
  40659b:	mov    (%rax),%edi
  40659d:	cmp    $0xffffffff,%edi
  4065a0:	je     4065b8 <db_mdf_exit+0x28>
  4065a2:	callq  405220 <os_file_close_normal@plt>
  4065a7:	mov    $0xffffffff,%edi
  4065ac:	callq  405390 <_exit@plt>
  4065b1:	nopl   0x0(%rax)
  4065b8:	callq  405390 <_exit@plt>
  4065bd:	nopl   (%rax)

00000000004065c0 <show_rlog_info>:
  4065c0:	push   %r15
  4065c2:	push   %r14
  4065c4:	push   %r13
  4065c6:	push   %r12
  4065c8:	push   %rbp
  4065c9:	push   %rbx
  4065ca:	sub    $0x78,%rsp
  4065ce:	lea    0x2262b3(%rip),%rbx        # 62c888 <buf>
  4065d5:	lea    0x227c6c(%rip),%r13        # 62e248 <sig>
  4065dc:	lea    0x2280e5(%rip),%r14        # 62e6c8 <ver>
  4065e3:	mov    (%rbx),%rax
  4065e6:	mov    %r13,%rdi
  4065e9:	mov    (%rax),%edx
  4065eb:	mov    %edx,0x0(%r13)
  4065ef:	movzwl 0x4(%rax),%ecx
  4065f3:	mov    %cx,0x4(%r13)
  4065f8:	mov    0x6(%rax),%esi
  4065fb:	movb   $0x0,0x6(%r13)
  406600:	movb   $0x0,0x4(%r14)
  406605:	mov    %esi,(%r14)
  406608:	lea    0x95c1(%rip),%rsi        # 40fbd0 <__dso_handle+0x8>
  40660f:	callq  4050f0 <strcasecmp@plt>
  406614:	test   %eax,%eax
  406616:	je     4067c0 <show_rlog_info+0x200>
  40661c:	lea    0x95b4(%rip),%rsi        # 40fbd7 <__dso_handle+0xf>
  406623:	mov    %r13,%rdi
  406626:	callq  4050f0 <strcasecmp@plt>
  40662b:	test   %eax,%eax
  40662d:	je     4067c0 <show_rlog_info+0x200>
  406633:	lea    0x228166(%rip),%rsi        # 62e7a0 <fil_path>
  40663a:	lea    0x959d(%rip),%rdi        # 40fbde <__dso_handle+0x16>
  406641:	xor    %eax,%eax
  406643:	callq  405180 <aq_printf_inner@plt>
  406648:	xor    %eax,%eax
  40664a:	callq  406590 <db_mdf_exit>
  40664f:	mov    (%rbx),%rax
  406652:	lea    0x2282ef(%rip),%rbp        # 62e948 <sta>
  406659:	lea    0x328560(%rip),%rcx        # 72ebc0 <chksum>
  406660:	lea    0x328519(%rip),%r9        # 72eb80 <n_magic>
  406667:	lea    0x328572(%rip),%r11        # 72ebe0 <db_magic>
  40666e:	lea    0x328533(%rip),%r15        # 72eba8 <len>
  406675:	mov    0xe(%rax),%edi
  406678:	mov    0xa(%rax),%esi
  40667b:	mov    0x12(%rax),%r8d
  40667f:	mov    0x16(%rax),%r10d
  406683:	mov    0x2c(%rax),%r12
  406687:	mov    0x34(%rax),%rdx
  40668b:	mov    %edi,0x0(%rbp)
  40668e:	movzwl 0x22(%rax),%edi
  406692:	mov    %esi,(%rcx)
  406694:	mov    %r8d,(%r9)
  406697:	mov    %r10d,(%r11)
  40669a:	mov    %r12,(%r15)
  40669d:	lea    0x328534(%rip),%rbx        # 72ebd8 <free_value>
  4066a4:	mov    0x1a(%rax),%rsi
  4066a8:	lea    0x3284e9(%rip),%rcx        # 72eb98 <clsn>
  4066af:	lea    0x2280c2(%rip),%rbp        # 62e778 <clsn_fil>
  4066b6:	mov    0x24(%rax),%r8
  4066ba:	lea    0x22828f(%rip),%r9        # 62e950 <clsn_off>
  4066c1:	mov    0x5a(%rax),%r10d
  4066c5:	lea    0x2280a4(%rip),%r11        # 62e770 <pemnt_magic>
  4066cc:	mov    0x5e(%rax),%r12d
  4066d0:	lea    0x228089(%rip),%r15        # 62e760 <file_id>
  4066d7:	mov    %rdx,(%rbx)
  4066da:	mov    %rsi,(%rcx)
  4066dd:	mov    %di,0x0(%rbp)
  4066e1:	mov    %r8,(%r9)
  4066e4:	mov    %r10d,(%r11)
  4066e7:	mov    %r12d,(%r15)
  4066ea:	mov    0x800(%rax),%rdi
  4066f1:	lea    0x227fc8(%rip),%rbp        # 62e6c0 <arch_lsn>
  4066f8:	mov    0x67(%rax),%rdx
  4066fc:	lea    0x228265(%rip),%rbx        # 62e968 <next_seq>
  406703:	mov    0x6f(%rax),%rsi
  406707:	lea    0x22819a(%rip),%rcx        # 62e8a8 <g_next_seq>
  40670e:	mov    0x815(%rax),%r8
  406715:	lea    0x32846c(%rip),%r9        # 72eb88 <arch_seq>
  40671c:	mov    0x80c(%rax),%r10d
  406723:	lea    0x22821a(%rip),%r11        # 62e944 <dbversion>
  40672a:	mov    %rdi,0x0(%rbp)
  40672e:	movzbl 0x94(%rax),%edi
  406735:	mov    %rdx,(%rbx)
  406738:	mov    %rsi,(%rcx)
  40673b:	mov    %r8,(%r9)
  40673e:	mov    %r10d,(%r11)
  406741:	mov    0x62(%rax),%r12d
  406745:	lea    0x228018(%rip),%r15        # 62e764 <min_exec_version>
  40674c:	mov    0x7b(%rax),%edx
  40674f:	lea    0x32847a(%rip),%rbx        # 72ebd0 <min_dct_version>
  406756:	mov    0x90(%rax),%esi
  40675c:	lea    0x328421(%rip),%rcx        # 72eb84 <p_db_magic>
  406763:	lea    0x32842a(%rip),%rbp        # 72eb94 <n_apply_ep>
  40676a:	mov    0x95(%rax),%r8
  406771:	lea    0x227e28(%rip),%r9        # 62e5a0 <apply_info_lsn>
  406778:	mov    0x263(%rax),%r10d
  40677f:	mov    0x267(%rax),%r11d
  406786:	mov    %r12d,(%r15)
  406789:	mov    %edx,(%rbx)
  40678b:	mov    %esi,(%rcx)
  40678d:	mov    %dil,0x0(%rbp)
  406791:	mov    %r8,(%r9)
  406794:	mov    %r10d,0xc(%rsp)
  406799:	mov    %r11d,0x8(%rsp)
  40679e:	mov    0x26b(%rax),%r12
  4067a5:	mov    0x273(%rax),%r15
  4067ac:	mov    %r12,0x10(%rsp)
  4067b1:	mov    %r15,(%rsp)
  4067b5:	jmpq   406956 <show_rlog_info+0x396>
  4067ba:	nopw   0x0(%rax,%rax,1)
  4067c0:	mov    %r14,%rdi
  4067c3:	callq  4050a0 <rfil_ver_to_number@plt>
  4067c8:	cmp    $0x6fff,%eax
  4067cd:	ja     407248 <show_rlog_info+0xc88>
  4067d3:	lea    0x227fc6(%rip),%rsi        # 62e7a0 <fil_path>
  4067da:	lea    0x93fd(%rip),%rdi        # 40fbde <__dso_handle+0x16>
  4067e1:	xor    %eax,%eax
  4067e3:	callq  405180 <aq_printf_inner@plt>
  4067e8:	xor    %eax,%eax
  4067ea:	callq  406590 <db_mdf_exit>
  4067ef:	mov    (%rbx),%rax
  4067f2:	lea    0x22814f(%rip),%r9        # 62e948 <sta>
  4067f9:	lea    0x3283c0(%rip),%rbp        # 72ebc0 <chksum>
  406800:	lea    0x328379(%rip),%r11        # 72eb80 <n_magic>
  406807:	lea    0x3283d2(%rip),%r15        # 72ebe0 <db_magic>
  40680e:	lea    0x328393(%rip),%rbx        # 72eba8 <len>
  406815:	mov    0xe(%rax),%r8d
  406819:	mov    0xa(%rax),%edi
  40681c:	mov    0x12(%rax),%r10d
  406820:	mov    0x16(%rax),%r12d
  406824:	mov    0x2c(%rax),%rdx
  406828:	mov    0x34(%rax),%rsi
  40682c:	mov    %r8d,(%r9)
  40682f:	movzwl 0x22(%rax),%r8d
  406834:	mov    %edi,0x0(%rbp)
  406837:	mov    %r10d,(%r11)
  40683a:	mov    %r12d,(%r15)
  40683d:	mov    %rdx,(%rbx)
  406840:	lea    0x328391(%rip),%rcx        # 72ebd8 <free_value>
  406847:	mov    0x1a(%rax),%rdi
  40684b:	lea    0x328346(%rip),%rbp        # 72eb98 <clsn>
  406852:	lea    0x227f1f(%rip),%r9        # 62e778 <clsn_fil>
  406859:	mov    0x24(%rax),%r10
  40685d:	lea    0x2280ec(%rip),%r11        # 62e950 <clsn_off>
  406864:	mov    0x5a(%rax),%r12d
  406868:	lea    0x227f01(%rip),%r15        # 62e770 <pemnt_magic>
  40686f:	mov    0x5e(%rax),%edx
  406872:	lea    0x227ee7(%rip),%rbx        # 62e760 <file_id>
  406879:	mov    %rsi,(%rcx)
  40687c:	mov    %rdi,0x0(%rbp)
  406880:	mov    %r8w,(%r9)
  406884:	mov    %r10,(%r11)
  406887:	mov    %r12d,(%r15)
  40688a:	mov    %edx,(%rbx)
  40688c:	mov    0x800(%rax),%r8
  406893:	lea    0x227e26(%rip),%r9        # 62e6c0 <arch_lsn>
  40689a:	mov    0x67(%rax),%rsi
  40689e:	lea    0x2280c3(%rip),%rcx        # 62e968 <next_seq>
  4068a5:	mov    0x6f(%rax),%rdi
  4068a9:	lea    0x227ff8(%rip),%rbp        # 62e8a8 <g_next_seq>
  4068b0:	mov    0x815(%rax),%r10
  4068b7:	lea    0x3282ca(%rip),%r11        # 72eb88 <arch_seq>
  4068be:	mov    0x80c(%rax),%r12d
  4068c5:	lea    0x228078(%rip),%r15        # 62e944 <dbversion>
  4068cc:	mov    %r8,(%r9)
  4068cf:	movzbl 0x94(%rax),%r8d
  4068d7:	mov    %rsi,(%rcx)
  4068da:	mov    %rdi,0x0(%rbp)
  4068de:	mov    %r10,(%r11)
  4068e1:	mov    %r12d,(%r15)
  4068e4:	mov    0x62(%rax),%edx
  4068e7:	lea    0x227e76(%rip),%rbx        # 62e764 <min_exec_version>
  4068ee:	mov    0x7b(%rax),%esi
  4068f1:	lea    0x3282d8(%rip),%rcx        # 72ebd0 <min_dct_version>
  4068f8:	mov    0x90(%rax),%edi
  4068fe:	lea    0x32827f(%rip),%rbp        # 72eb84 <p_db_magic>
  406905:	lea    0x328288(%rip),%r9        # 72eb94 <n_apply_ep>
  40690c:	mov    0x95(%rax),%r10
  406913:	lea    0x227c86(%rip),%r11        # 62e5a0 <apply_info_lsn>
  40691a:	mov    0x263(%rax),%r12d
  406921:	mov    0x267(%rax),%r15d
  406928:	mov    %edx,(%rbx)
  40692a:	mov    %esi,(%rcx)
  40692c:	mov    %edi,0x0(%rbp)
  40692f:	mov    %r8b,(%r9)
  406932:	mov    %r10,(%r11)
  406935:	mov    %r12d,0xc(%rsp)
  40693a:	mov    %r15d,0x8(%rsp)
  40693f:	mov    0x26b(%rax),%rdx
  406946:	mov    0x273(%rax),%rbx
  40694d:	mov    %rdx,0x10(%rsp)
  406952:	mov    %rbx,(%rsp)
  406956:	lea    0x227e0f(%rip),%rbx        # 62e76c <rpkg_crc_stand>
  40695d:	lea    0x32829c(%rip),%rcx        # 72ec00 <pkg_seq_arr>
  406964:	mov    %rbx,0x20(%rsp)
  406969:	movzbl 0x293(%rax),%edx
  406970:	mov    %dl,(%rbx)
  406972:	movzwl 0xa7(%rax),%ebp
  406979:	movzwl 0xa1(%rax),%edi
  406980:	mov    0xa3(%rax),%r8d
  406987:	movzwl 0xad(%rax),%r9d
  40698f:	movzwl 0xb3(%rax),%r11d
  406997:	movzwl 0xb9(%rax),%r15d
  40699f:	mov    0x9d(%rax),%esi
  4069a5:	mov    0xa9(%rax),%r10d
  4069ac:	mov    0xaf(%rax),%r12d
  4069b3:	shl    $0x20,%rbp
  4069b7:	mov    0xb5(%rax),%ebx
  4069bd:	add    %r8,%rbp
  4069c0:	shl    $0x20,%rdi
  4069c4:	shl    $0x20,%r9
  4069c8:	shl    $0x20,%r11
  4069cc:	movzwl 0xbf(%rax),%edx
  4069d3:	shl    $0x20,%r15
  4069d7:	movzwl 0xcb(%rax),%r8d
  4069df:	add    %rsi,%rdi
  4069e2:	add    %r10,%r9
  4069e5:	add    %r12,%r11
  4069e8:	movzwl 0xd1(%rax),%r10d
  4069f0:	add    %rbx,%r15
  4069f3:	mov    %rbp,0x8(%rcx)
  4069f7:	movzwl 0xd7(%rax),%r12d
  4069ff:	movzwl 0xc5(%rax),%ebp
  406a06:	mov    0xc1(%rax),%esi
  406a0c:	shl    $0x20,%rdx
  406a10:	mov    %rdi,(%rcx)
  406a13:	mov    %r9,0x10(%rcx)
  406a17:	shl    $0x20,%r8
  406a1b:	mov    0xbb(%rax),%edi
  406a21:	mov    0xc7(%rax),%r9d
  406a28:	shl    $0x20,%r10
  406a2c:	mov    %r11,0x18(%rcx)
  406a30:	mov    %r15,0x20(%rcx)
  406a34:	shl    $0x20,%r12
  406a38:	mov    0xcd(%rax),%r11d
  406a3f:	mov    0xd3(%rax),%r15d
  406a46:	shl    $0x20,%rbp
  406a4a:	add    %rsi,%rbp
  406a4d:	add    %rdi,%rdx
  406a50:	add    %r9,%r8
  406a53:	mov    %rbp,0x30(%rcx)
  406a57:	mov    %rdx,0x28(%rcx)
  406a5b:	mov    %r8,0x38(%rcx)
  406a5f:	add    %r11,%r10
  406a62:	add    %r15,%r12
  406a65:	mov    %r10,0x40(%rcx)
  406a69:	mov    %r12,0x48(%rcx)
  406a6d:	movzwl 0xdd(%rax),%ebx
  406a74:	mov    0xd9(%rax),%edx
  406a7a:	movzwl 0xe3(%rax),%edi
  406a81:	movzwl 0xe9(%rax),%r8d
  406a89:	movzwl 0xef(%rax),%r9d
  406a91:	movzwl 0xf5(%rax),%r11d
  406a99:	movzwl 0xfb(%rax),%r15d
  406aa1:	mov    0xdf(%rax),%ebp
  406aa7:	shl    $0x20,%rbx
  406aab:	mov    0xe5(%rax),%esi
  406ab1:	mov    0xeb(%rax),%r10d
  406ab8:	add    %rdx,%rbx
  406abb:	mov    0xf1(%rax),%r12d
  406ac2:	shl    $0x20,%rdi
  406ac6:	mov    %rbx,0x50(%rcx)
  406aca:	mov    0xf7(%rax),%ebx
  406ad0:	shl    $0x20,%r8
  406ad4:	shl    $0x20,%r9
  406ad8:	shl    $0x20,%r11
  406adc:	shl    $0x20,%r15
  406ae0:	add    %rbp,%rdi
  406ae3:	add    %rsi,%r8
  406ae6:	add    %r10,%r9
  406ae9:	add    %r12,%r11
  406aec:	mov    %rdi,0x58(%rcx)
  406af0:	lea    0x227dc9(%rip),%r12        # 62e8c0 <apply_lsn_arr>
  406af7:	add    %rbx,%r15
  406afa:	mov    %r11,0x70(%rcx)
  406afe:	mov    %r8,0x60(%rcx)
  406b02:	mov    %r15,0x78(%rcx)
  406b06:	mov    %r9,0x68(%rcx)
  406b0a:	mov    %rcx,0x28(%rsp)
  406b0f:	mov    0xfd(%rax),%rcx
  406b16:	mov    %rcx,(%r12)
  406b1a:	mov    0x105(%rax),%rdx
  406b21:	mov    %rdx,0x8(%r12)
  406b26:	mov    0x10d(%rax),%rdi
  406b2d:	mov    %rdi,0x10(%r12)
  406b32:	mov    0x115(%rax),%rbp
  406b39:	mov    %rbp,0x18(%r12)
  406b3e:	mov    0x11d(%rax),%r8
  406b45:	mov    %r8,0x20(%r12)
  406b4a:	mov    0x125(%rax),%rsi
  406b51:	mov    %rsi,0x28(%r12)
  406b56:	mov    0x12d(%rax),%r9
  406b5d:	mov    %r9,0x30(%r12)
  406b62:	mov    0x135(%rax),%r10
  406b69:	mov    0x17d(%rax),%esi
  406b6f:	lea    0x227b57(%rip),%r9        # 62e6cd <recv_n_apply_ep>
  406b76:	mov    %r10,0x38(%r12)
  406b7b:	mov    0x13d(%rax),%r11
  406b82:	mov    %r11,0x40(%r12)
  406b87:	mov    0x145(%rax),%r15
  406b8e:	mov    %r15,0x48(%r12)
  406b93:	mov    0x14d(%rax),%rbx
  406b9a:	lea    0x227bc7(%rip),%r15        # 62e768 <recv_p_db_magic>
  406ba1:	mov    %rbx,0x50(%r12)
  406ba6:	mov    0x155(%rax),%rcx
  406bad:	mov    %rcx,0x58(%r12)
  406bb2:	mov    0x15d(%rax),%rdx
  406bb9:	mov    %rdx,0x60(%r12)
  406bbe:	mov    0x165(%rax),%rdi
  406bc5:	mov    %rdi,0x68(%r12)
  406bca:	mov    0x16d(%rax),%rbp
  406bd1:	mov    %rbp,0x70(%r12)
  406bd6:	mov    0x175(%rax),%r8
  406bdd:	mov    %esi,(%r15)
  406be0:	mov    %r9,0x18(%rsp)
  406be5:	lea    0x227af4(%rip),%rbp        # 62e6e0 <recv_pkg_seq_arr>
  406bec:	mov    %r8,0x78(%r12)
  406bf1:	movzbl 0x181(%rax),%r10d
  406bf9:	mov    %r10b,(%r9)
  406bfc:	movzwl 0x186(%rax),%r11d
  406c04:	mov    0x182(%rax),%ebx
  406c0a:	movzwl 0x18c(%rax),%ecx
  406c11:	movzwl 0x192(%rax),%edi
  406c18:	mov    0x188(%rax),%edx
  406c1e:	mov    0x18e(%rax),%r8d
  406c25:	shl    $0x20,%r11
  406c29:	add    %rbx,%r11
  406c2c:	shl    $0x20,%rcx
  406c30:	shl    $0x20,%rdi
  406c34:	add    %rdx,%rcx
  406c37:	mov    %r11,0x0(%rbp)
  406c3b:	add    %r8,%rdi
  406c3e:	mov    %rcx,0x8(%rbp)
  406c42:	mov    %rdi,0x10(%rbp)
  406c46:	movzwl 0x19e(%rax),%r10d
  406c4e:	movzwl 0x1a4(%rax),%ebx
  406c55:	movzwl 0x198(%rax),%r9d
  406c5d:	mov    0x19a(%rax),%r11d
  406c64:	mov    0x1a0(%rax),%ecx
  406c6a:	movzwl 0x1aa(%rax),%edx
  406c71:	mov    0x194(%rax),%esi
  406c77:	mov    0x1a6(%rax),%edi
  406c7d:	shl    $0x20,%r10
  406c81:	movzwl 0x1b0(%rax),%r8d
  406c89:	shl    $0x20,%rbx
  406c8d:	shl    $0x20,%r9
  406c91:	add    %r11,%r10
  406c94:	add    %rcx,%rbx
  406c97:	movzwl 0x1bc(%rax),%r11d
  406c9f:	shl    $0x20,%rdx
  406ca3:	movzwl 0x1c2(%rax),%ecx
  406caa:	add    %rsi,%r9
  406cad:	add    %rdi,%rdx
  406cb0:	mov    %r10,0x20(%rbp)
  406cb4:	mov    %rbx,0x28(%rbp)
  406cb8:	movzwl 0x1b6(%rax),%r10d
  406cc0:	mov    0x1b8(%rax),%ebx
  406cc6:	shl    $0x20,%r8
  406cca:	mov    0x1b2(%rax),%esi
  406cd0:	mov    %r9,0x18(%rbp)
  406cd4:	shl    $0x20,%r11
  406cd8:	mov    0x1ac(%rax),%r9d
  406cdf:	mov    %rdx,0x30(%rbp)
  406ce3:	shl    $0x20,%rcx
  406ce7:	mov    0x1be(%rax),%edx
  406ced:	movzwl 0x1c8(%rax),%edi
  406cf4:	add    %rbx,%r11
  406cf7:	shl    $0x20,%r10
  406cfb:	movzwl 0x1da(%rax),%ebx
  406d02:	add    %rsi,%r10
  406d05:	mov    %r11,0x48(%rbp)
  406d09:	movzwl 0x1d4(%rax),%r11d
  406d11:	add    %r9,%r8
  406d14:	movzwl 0x1ce(%rax),%r9d
  406d1c:	mov    0x1d0(%rax),%esi
  406d22:	add    %rdx,%rcx
  406d25:	mov    %r8,0x38(%rbp)
  406d29:	mov    %r10,0x40(%rbp)
  406d2d:	mov    0x1c4(%rax),%r8d
  406d34:	mov    0x1ca(%rax),%r10d
  406d3b:	shl    $0x20,%rdi
  406d3f:	mov    %rcx,0x50(%rbp)
  406d43:	mov    0x1d6(%rax),%ecx
  406d49:	shl    $0x20,%r11
  406d4d:	shl    $0x20,%r9
  406d51:	shl    $0x20,%rbx
  406d55:	add    %rsi,%r11
  406d58:	mov    %r11,0x68(%rbp)
  406d5c:	add    %r8,%rdi
  406d5f:	add    %r10,%r9
  406d62:	add    %rcx,%rbx
  406d65:	mov    %rdi,0x58(%rbp)
  406d69:	mov    %r9,0x60(%rbp)
  406d6d:	mov    %rbx,0x70(%rbp)
  406d71:	movzwl 0x1e0(%rax),%edx
  406d78:	mov    0x1dc(%rax),%edi
  406d7e:	lea    0x2278bb(%rip),%rbx        # 62e640 <recv_apply_lsn_arr>
  406d85:	shl    $0x20,%rdx
  406d89:	add    %rdi,%rdx
  406d8c:	mov    %rdx,0x78(%rbp)
  406d90:	mov    0x1e2(%rax),%r8
  406d97:	mov    %r8,(%rbx)
  406d9a:	mov    0x1ea(%rax),%r9
  406da1:	mov    %r9,0x8(%rbx)
  406da5:	mov    0x1f2(%rax),%r10
  406dac:	mov    %r10,0x10(%rbx)
  406db0:	mov    0x1fa(%rax),%r11
  406db7:	mov    %r11,0x18(%rbx)
  406dbb:	mov    0x202(%rax),%rsi
  406dc2:	mov    %rsi,0x20(%rbx)
  406dc6:	mov    0x20a(%rax),%rcx
  406dcd:	mov    %rcx,0x28(%rbx)
  406dd1:	mov    0x212(%rax),%rdx
  406dd8:	mov    %rdx,0x30(%rbx)
  406ddc:	mov    0x21a(%rax),%rdi
  406de3:	mov    %rdi,0x38(%rbx)
  406de7:	mov    0x222(%rax),%r8
  406dee:	lea    0x985b(%rip),%rdi        # 410650 <__dso_handle+0xa88>
  406df5:	mov    %r8,0x40(%rbx)
  406df9:	mov    0x22a(%rax),%r9
  406e00:	mov    %r9,0x48(%rbx)
  406e04:	mov    0x232(%rax),%r10
  406e0b:	mov    %r10,0x50(%rbx)
  406e0f:	mov    0x23a(%rax),%r11
  406e16:	mov    %r11,0x58(%rbx)
  406e1a:	mov    0x242(%rax),%rsi
  406e21:	mov    %rsi,0x60(%rbx)
  406e25:	mov    0x24a(%rax),%rcx
  406e2c:	mov    %rcx,0x68(%rbx)
  406e30:	mov    0x252(%rax),%rdx
  406e37:	mov    %rdx,0x70(%rbx)
  406e3b:	mov    0x25a(%rax),%rax
  406e42:	mov    %rax,0x78(%rbx)
  406e46:	xor    %eax,%eax
  406e48:	callq  405180 <aq_printf_inner@plt>
  406e4d:	lea    0x8da0(%rip),%rdi        # 40fbf4 <__dso_handle+0x2c>
  406e54:	xor    %eax,%eax
  406e56:	mov    %r13,%rsi
  406e59:	callq  405180 <aq_printf_inner@plt>
  406e5e:	lea    0x8d9b(%rip),%rdi        # 40fc00 <__dso_handle+0x38>
  406e65:	mov    %r14,%rsi
  406e68:	xor    %eax,%eax
  406e6a:	callq  405180 <aq_printf_inner@plt>
  406e6f:	lea    0x327d4a(%rip),%r13        # 72ebc0 <chksum>
  406e76:	lea    0x8d8f(%rip),%rdi        # 40fc0c <__dso_handle+0x44>
  406e7d:	xor    %eax,%eax
  406e7f:	mov    0x0(%r13),%esi
  406e83:	callq  405180 <aq_printf_inner@plt>
  406e88:	lea    0x227ab9(%rip),%r14        # 62e948 <sta>
  406e8f:	lea    0x8d85(%rip),%rdi        # 40fc1b <__dso_handle+0x53>
  406e96:	xor    %eax,%eax
  406e98:	mov    (%r14),%esi
  406e9b:	callq  405180 <aq_printf_inner@plt>
  406ea0:	lea    0x327cd9(%rip),%rdi        # 72eb80 <n_magic>
  406ea7:	xor    %eax,%eax
  406ea9:	mov    (%rdi),%esi
  406eab:	lea    0x8d75(%rip),%rdi        # 40fc27 <__dso_handle+0x5f>
  406eb2:	callq  405180 <aq_printf_inner@plt>
  406eb7:	lea    0x327d22(%rip),%r8        # 72ebe0 <db_magic>
  406ebe:	lea    0x8d72(%rip),%rdi        # 40fc37 <__dso_handle+0x6f>
  406ec5:	xor    %eax,%eax
  406ec7:	mov    (%r8),%esi
  406eca:	callq  405180 <aq_printf_inner@plt>
  406ecf:	lea    0x327cd2(%rip),%r9        # 72eba8 <len>
  406ed6:	lea    0x8d6b(%rip),%rdi        # 40fc48 <__dso_handle+0x80>
  406edd:	xor    %eax,%eax
  406edf:	mov    (%r9),%rsi
  406ee2:	callq  405180 <aq_printf_inner@plt>
  406ee7:	lea    0x327cea(%rip),%r10        # 72ebd8 <free_value>
  406eee:	lea    0x8d61(%rip),%rdi        # 40fc56 <__dso_handle+0x8e>
  406ef5:	xor    %eax,%eax
  406ef7:	mov    (%r10),%rsi
  406efa:	callq  405180 <aq_printf_inner@plt>
  406eff:	lea    0x327c92(%rip),%r11        # 72eb98 <clsn>
  406f06:	lea    0x8d58(%rip),%rdi        # 40fc65 <__dso_handle+0x9d>
  406f0d:	xor    %eax,%eax
  406f0f:	mov    (%r11),%rsi
  406f12:	callq  405180 <aq_printf_inner@plt>
  406f17:	lea    0x22785a(%rip),%rsi        # 62e778 <clsn_fil>
  406f1e:	lea    0x8d4f(%rip),%rdi        # 40fc74 <__dso_handle+0xac>
  406f25:	xor    %eax,%eax
  406f27:	movzwl (%rsi),%esi
  406f2a:	callq  405180 <aq_printf_inner@plt>
  406f2f:	lea    0x227a1a(%rip),%rcx        # 62e950 <clsn_off>
  406f36:	lea    0x8d49(%rip),%rdi        # 40fc86 <__dso_handle+0xbe>
  406f3d:	xor    %eax,%eax
  406f3f:	mov    (%rcx),%rsi
  406f42:	callq  405180 <aq_printf_inner@plt>
  406f47:	lea    0x227822(%rip),%rdx        # 62e770 <pemnt_magic>
  406f4e:	lea    0x8d45(%rip),%rdi        # 40fc9a <__dso_handle+0xd2>
  406f55:	xor    %eax,%eax
  406f57:	mov    (%rdx),%esi
  406f59:	callq  405180 <aq_printf_inner@plt>
  406f5e:	lea    0x2277fb(%rip),%rax        # 62e760 <file_id>
  406f65:	lea    0x8d43(%rip),%rdi        # 40fcaf <__dso_handle+0xe7>
  406f6c:	mov    (%rax),%esi
  406f6e:	xor    %eax,%eax
  406f70:	callq  405180 <aq_printf_inner@plt>
  406f75:	lea    0x2279ec(%rip),%r13        # 62e968 <next_seq>
  406f7c:	lea    0x8d3c(%rip),%rdi        # 40fcbf <__dso_handle+0xf7>
  406f83:	xor    %eax,%eax
  406f85:	mov    0x0(%r13),%rsi
  406f89:	lea    0x30(%rsp),%r13
  406f8e:	callq  405180 <aq_printf_inner@plt>
  406f93:	lea    0x22790e(%rip),%r14        # 62e8a8 <g_next_seq>
  406f9a:	lea    0x8d32(%rip),%rdi        # 40fcd3 <__dso_handle+0x10b>
  406fa1:	xor    %eax,%eax
  406fa3:	mov    (%r14),%rsi
  406fa6:	callq  405180 <aq_printf_inner@plt>
  406fab:	lea    0x22770e(%rip),%rdi        # 62e6c0 <arch_lsn>
  406fb2:	xor    %eax,%eax
  406fb4:	mov    (%rdi),%rsi
  406fb7:	lea    0x8d2b(%rip),%rdi        # 40fce9 <__dso_handle+0x121>
  406fbe:	callq  405180 <aq_printf_inner@plt>
  406fc3:	lea    0x327bbe(%rip),%r8        # 72eb88 <arch_seq>
  406fca:	lea    0x8d2c(%rip),%rdi        # 40fcfd <__dso_handle+0x135>
  406fd1:	xor    %eax,%eax
  406fd3:	mov    (%r8),%rsi
  406fd6:	callq  405180 <aq_printf_inner@plt>
  406fdb:	lea    0x227962(%rip),%r9        # 62e944 <dbversion>
  406fe2:	lea    0x8d28(%rip),%rdi        # 40fd11 <__dso_handle+0x149>
  406fe9:	xor    %eax,%eax
  406feb:	mov    (%r9),%esi
  406fee:	callq  405180 <aq_printf_inner@plt>
  406ff3:	lea    0x22776a(%rip),%r10        # 62e764 <min_exec_version>
  406ffa:	mov    %r13,%rsi
  406ffd:	mov    (%r10),%edi
  407000:	callq  4052e0 <utl_number_to_version@plt>
  407005:	lea    0x8d1a(%rip),%rdi        # 40fd26 <__dso_handle+0x15e>
  40700c:	mov    %r13,%rsi
  40700f:	xor    %eax,%eax
  407011:	callq  405180 <aq_printf_inner@plt>
  407016:	lea    0x327bb3(%rip),%r11        # 72ebd0 <min_dct_version>
  40701d:	lea    0x8d1c(%rip),%rdi        # 40fd40 <__dso_handle+0x178>
  407024:	xor    %eax,%eax
  407026:	mov    (%r11),%esi
  407029:	callq  405180 <aq_printf_inner@plt>
  40702e:	lea    0x327b4f(%rip),%rsi        # 72eb84 <p_db_magic>
  407035:	lea    0x8d1e(%rip),%rdi        # 40fd5a <__dso_handle+0x192>
  40703c:	xor    %eax,%eax
  40703e:	mov    (%rsi),%esi
  407040:	callq  405180 <aq_printf_inner@plt>
  407045:	lea    0x327b48(%rip),%rcx        # 72eb94 <n_apply_ep>
  40704c:	lea    0x8d1b(%rip),%rdi        # 40fd6e <__dso_handle+0x1a6>
  407053:	xor    %eax,%eax
  407055:	movzbl (%rcx),%esi
  407058:	callq  405180 <aq_printf_inner@plt>
  40705d:	lea    0x22753c(%rip),%rdx        # 62e5a0 <apply_info_lsn>
  407064:	lea    0x8d17(%rip),%rdi        # 40fd82 <__dso_handle+0x1ba>
  40706b:	xor    %eax,%eax
  40706d:	mov    (%rdx),%rsi
  407070:	callq  405180 <aq_printf_inner@plt>
  407075:	mov    0x28(%rsp),%rax
  40707a:	lea    0x8d1b(%rip),%rdi        # 40fd9c <__dso_handle+0x1d4>
  407081:	mov    (%rax),%rsi
  407084:	xor    %eax,%eax
  407086:	callq  405180 <aq_printf_inner@plt>
  40708b:	mov    0x28(%rsp),%rdi
  407090:	lea    0x8(%rdi),%r14
  407094:	lea    0x80(%rdi),%r13
  40709b:	nopl   0x0(%rax,%rax,1)
  4070a0:	mov    (%r14),%rsi
  4070a3:	lea    0x8d08(%rip),%rdi        # 40fdb2 <__dso_handle+0x1ea>
  4070aa:	xor    %eax,%eax
  4070ac:	add    $0x8,%r14
  4070b0:	callq  405180 <aq_printf_inner@plt>
  4070b5:	cmp    %r13,%r14
  4070b8:	jne    4070a0 <show_rlog_info+0xae0>
  4070ba:	lea    0x8cf8(%rip),%rdi        # 40fdb9 <__dso_handle+0x1f1>
  4070c1:	xor    %eax,%eax
  4070c3:	lea    0x8(%r12),%r14
  4070c8:	sub    $0xffffffffffffff80,%r12
  4070cc:	callq  405180 <aq_printf_inner@plt>
  4070d1:	mov    -0x80(%r12),%rsi
  4070d6:	lea    0x8cdf(%rip),%rdi        # 40fdbc <__dso_handle+0x1f4>
  4070dd:	xor    %eax,%eax
  4070df:	callq  405180 <aq_printf_inner@plt>
  4070e4:	nopl   0x0(%rax)
  4070e8:	mov    (%r14),%rsi
  4070eb:	lea    0x8cc0(%rip),%rdi        # 40fdb2 <__dso_handle+0x1ea>
  4070f2:	xor    %eax,%eax
  4070f4:	add    $0x8,%r14
  4070f8:	callq  405180 <aq_printf_inner@plt>
  4070fd:	cmp    %r12,%r14
  407100:	jne    4070e8 <show_rlog_info+0xb28>
  407102:	lea    0x8cb0(%rip),%rdi        # 40fdb9 <__dso_handle+0x1f1>
  407109:	xor    %eax,%eax
  40710b:	callq  405180 <aq_printf_inner@plt>
  407110:	mov    (%r15),%esi
  407113:	lea    0x8cba(%rip),%rdi        # 40fdd4 <__dso_handle+0x20c>
  40711a:	xor    %eax,%eax
  40711c:	lea    0x8(%rbp),%r15
  407120:	sub    $0xffffffffffffff80,%rbp
  407124:	callq  405180 <aq_printf_inner@plt>
  407129:	mov    0x18(%rsp),%r12
  40712e:	lea    0x8cb8(%rip),%rdi        # 40fded <__dso_handle+0x225>
  407135:	xor    %eax,%eax
  407137:	movzbl (%r12),%esi
  40713c:	callq  405180 <aq_printf_inner@plt>
  407141:	mov    -0x80(%rbp),%rsi
  407145:	lea    0x8cba(%rip),%rdi        # 40fe06 <__dso_handle+0x23e>
  40714c:	xor    %eax,%eax
  40714e:	callq  405180 <aq_printf_inner@plt>
  407153:	nopl   0x0(%rax,%rax,1)
  407158:	mov    (%r15),%rsi
  40715b:	lea    0x8c50(%rip),%rdi        # 40fdb2 <__dso_handle+0x1ea>
  407162:	xor    %eax,%eax
  407164:	add    $0x8,%r15
  407168:	callq  405180 <aq_printf_inner@plt>
  40716d:	cmp    %rbp,%r15
  407170:	jne    407158 <show_rlog_info+0xb98>
  407172:	lea    0x8c40(%rip),%rdi        # 40fdb9 <__dso_handle+0x1f1>
  407179:	xor    %eax,%eax
  40717b:	lea    0x8(%rbx),%rbp
  40717f:	sub    $0xffffffffffffff80,%rbx
  407183:	callq  405180 <aq_printf_inner@plt>
  407188:	mov    -0x80(%rbx),%rsi
  40718c:	lea    0x8c8e(%rip),%rdi        # 40fe21 <__dso_handle+0x259>
  407193:	xor    %eax,%eax
  407195:	callq  405180 <aq_printf_inner@plt>
  40719a:	nopw   0x0(%rax,%rax,1)
  4071a0:	mov    0x0(%rbp),%rsi
  4071a4:	lea    0x8c07(%rip),%rdi        # 40fdb2 <__dso_handle+0x1ea>
  4071ab:	xor    %eax,%eax
  4071ad:	add    $0x8,%rbp
  4071b1:	callq  405180 <aq_printf_inner@plt>
  4071b6:	cmp    %rbx,%rbp
  4071b9:	jne    4071a0 <show_rlog_info+0xbe0>
  4071bb:	lea    0x8bf7(%rip),%rdi        # 40fdb9 <__dso_handle+0x1f1>
  4071c2:	xor    %eax,%eax
  4071c4:	callq  405180 <aq_printf_inner@plt>
  4071c9:	mov    0xc(%rsp),%esi
  4071cd:	lea    0x8c6a(%rip),%rdi        # 40fe3e <__dso_handle+0x276>
  4071d4:	xor    %eax,%eax
  4071d6:	callq  405180 <aq_printf_inner@plt>
  4071db:	mov    0x8(%rsp),%esi
  4071df:	lea    0x8c6b(%rip),%rdi        # 40fe51 <__dso_handle+0x289>
  4071e6:	xor    %eax,%eax
  4071e8:	callq  405180 <aq_printf_inner@plt>
  4071ed:	mov    0x10(%rsp),%rsi
  4071f2:	lea    0x8c69(%rip),%rdi        # 40fe62 <__dso_handle+0x29a>
  4071f9:	xor    %eax,%eax
  4071fb:	callq  405180 <aq_printf_inner@plt>
  407200:	mov    (%rsp),%rsi
  407204:	lea    0x8c6a(%rip),%rdi        # 40fe75 <__dso_handle+0x2ad>
  40720b:	xor    %eax,%eax
  40720d:	callq  405180 <aq_printf_inner@plt>
  407212:	mov    0x20(%rsp),%rbx
  407217:	lea    0x8c68(%rip),%rdi        # 40fe86 <__dso_handle+0x2be>
  40721e:	xor    %eax,%eax
  407220:	movzbl (%rbx),%esi
  407223:	callq  405180 <aq_printf_inner@plt>
  407228:	lea    0x9421(%rip),%rdi        # 410650 <__dso_handle+0xa88>
  40722f:	xor    %eax,%eax
  407231:	callq  405180 <aq_printf_inner@plt>
  407236:	add    $0x78,%rsp
  40723a:	pop    %rbx
  40723b:	pop    %rbp
  40723c:	pop    %r12
  40723e:	pop    %r13
  407240:	pop    %r14
  407242:	pop    %r15
  407244:	retq   
  407245:	nopl   (%rax)
  407248:	mov    %r14,%rdi
  40724b:	callq  4050a0 <rfil_ver_to_number@plt>
  407250:	cmp    $0x7007,%eax
  407255:	ja     406633 <show_rlog_info+0x73>
  40725b:	jmpq   40664f <show_rlog_info+0x8f>

0000000000407260 <show_bmeta_info>:
  407260:	push   %r15
  407262:	lea    0x8c35(%rip),%rsi        # 40fe9e <__dso_handle+0x2d6>
  407269:	push   %r14
  40726b:	push   %r13
  40726d:	push   %r12
  40726f:	push   %rbp
  407270:	push   %rbx
  407271:	sub    $0x8,%rsp
  407275:	lea    0x22560c(%rip),%rbp        # 62c888 <buf>
  40727c:	lea    0x226fc5(%rip),%rbx        # 62e248 <sig>
  407283:	mov    0x0(%rbp),%r12
  407287:	mov    %rbx,%rdi
  40728a:	movzwl (%r12),%eax
  40728f:	movb   $0x0,0x2(%rbx)
  407293:	mov    %ax,(%rbx)
  407296:	callq  4050f0 <strcasecmp@plt>
  40729b:	test   %eax,%eax
  40729d:	jne    407488 <show_bmeta_info+0x228>
  4072a3:	mov    0x8(%r12),%edx
  4072a8:	lea    0x327931(%rip),%r15        # 72ebe0 <db_magic>
  4072af:	mov    0x14(%r12),%edi
  4072b4:	mov    0x10(%r12),%r8d
  4072b9:	lea    0x2272d8(%rip),%r14        # 62e598 <type>
  4072c0:	lea    0x3278c9(%rip),%r13        # 72eb90 <range>
  4072c7:	mov    0x24(%r12),%r11d
  4072cc:	mov    0x28(%r12),%eax
  4072d1:	mov    %edx,(%r15)
  4072d4:	lea    0x2272b9(%rip),%rbp        # 62e594 <compress_lv>
  4072db:	lea    0x3278e2(%rip),%rdx        # 72ebc4 <encrypt_type>
  4072e2:	mov    0xc(%r12),%ecx
  4072e7:	mov    0x18(%r12),%r9d
  4072ec:	lea    0x22747d(%rip),%rsi        # 62e770 <pemnt_magic>
  4072f3:	lea    0x227296(%rip),%r10        # 62e590 <level>
  4072fa:	mov    %edi,(%r14)
  4072fd:	mov    %r8d,0x0(%r13)
  407301:	mov    0x64(%r12),%edi
  407306:	lea    0x227653(%rip),%r8        # 62e960 <bakfile_num>
  40730d:	mov    %eax,(%rdx)
  40730f:	mov    %r11d,0x0(%rbp)
  407313:	lea    0x327966(%rip),%rax        # 72ec80 <oguid>
  40731a:	mov    0x8a8(%r12),%r11d
  407322:	lea    0x227453(%rip),%rdx        # 62e77c <sguid>
  407329:	mov    %r9d,(%r10)
  40732c:	mov    %ecx,(%rsi)
  40732e:	mov    0x68(%r12),%r9d
  407333:	lea    0x22761e(%rip),%rcx        # 62e958 <encrypt_id>
  40733a:	lea    0x22761b(%rip),%r10        # 62e95c <dbfile_num>
  407341:	mov    0x2c(%r12),%esi
  407346:	mov    0x8ac(%r12),%r12d
  40734e:	mov    %edi,(%r8)
  407351:	lea    0x92f8(%rip),%rdi        # 410650 <__dso_handle+0xa88>
  407358:	mov    %r11d,(%rax)
  40735b:	xor    %eax,%eax
  40735d:	mov    %esi,(%rcx)
  40735f:	mov    %r9d,(%r10)
  407362:	mov    %r12d,(%rdx)
  407365:	callq  405180 <aq_printf_inner@plt>
  40736a:	lea    0x8883(%rip),%rdi        # 40fbf4 <__dso_handle+0x2c>
  407371:	mov    %rbx,%rsi
  407374:	xor    %eax,%eax
  407376:	callq  405180 <aq_printf_inner@plt>
  40737b:	mov    (%r15),%esi
  40737e:	lea    0x8b1c(%rip),%rdi        # 40fea1 <__dso_handle+0x2d9>
  407385:	xor    %eax,%eax
  407387:	callq  405180 <aq_printf_inner@plt>
  40738c:	mov    (%r14),%esi
  40738f:	lea    0x8b1c(%rip),%rdi        # 40feb2 <__dso_handle+0x2ea>
  407396:	xor    %eax,%eax
  407398:	callq  405180 <aq_printf_inner@plt>
  40739d:	mov    0x0(%r13),%esi
  4073a1:	lea    0x8b17(%rip),%rdi        # 40febf <__dso_handle+0x2f7>
  4073a8:	xor    %eax,%eax
  4073aa:	callq  405180 <aq_printf_inner@plt>
  4073af:	lea    0x2271da(%rip),%rbx        # 62e590 <level>
  4073b6:	mov    (%rbx),%esi
  4073b8:	lea    0x8b0e(%rip),%rdi        # 40fecd <__dso_handle+0x305>
  4073bf:	xor    %eax,%eax
  4073c1:	callq  405180 <aq_printf_inner@plt>
  4073c6:	mov    0x0(%rbp),%esi
  4073c9:	lea    0x8b0b(%rip),%rdi        # 40fedb <__dso_handle+0x313>
  4073d0:	xor    %eax,%eax
  4073d2:	callq  405180 <aq_printf_inner@plt>
  4073d7:	lea    0x3277e6(%rip),%rbx        # 72ebc4 <encrypt_type>
  4073de:	lea    0x8b0d(%rip),%rdi        # 40fef2 <__dso_handle+0x32a>
  4073e5:	xor    %eax,%eax
  4073e7:	mov    (%rbx),%esi
  4073e9:	callq  405180 <aq_printf_inner@plt>
  4073ee:	lea    0x227563(%rip),%r15        # 62e958 <encrypt_id>
  4073f5:	lea    0x8b0b(%rip),%rdi        # 40ff07 <__dso_handle+0x33f>
  4073fc:	xor    %eax,%eax
  4073fe:	mov    (%r15),%esi
  407401:	callq  405180 <aq_printf_inner@plt>
  407406:	lea    0x227553(%rip),%r14        # 62e960 <bakfile_num>
  40740d:	lea    0x8b06(%rip),%rdi        # 40ff1a <__dso_handle+0x352>
  407414:	xor    %eax,%eax
  407416:	mov    (%r14),%esi
  407419:	callq  405180 <aq_printf_inner@plt>
  40741e:	lea    0x227537(%rip),%r13        # 62e95c <dbfile_num>
  407425:	lea    0x8b02(%rip),%rdi        # 40ff2e <__dso_handle+0x366>
  40742c:	xor    %eax,%eax
  40742e:	mov    0x0(%r13),%esi
  407432:	callq  405180 <aq_printf_inner@plt>
  407437:	lea    0x327842(%rip),%r12        # 72ec80 <oguid>
  40743e:	lea    0x8afd(%rip),%rdi        # 40ff42 <__dso_handle+0x37a>
  407445:	xor    %eax,%eax
  407447:	mov    (%r12),%esi
  40744b:	callq  405180 <aq_printf_inner@plt>
  407450:	lea    0x227325(%rip),%rbp        # 62e77c <sguid>
  407457:	lea    0x8af3(%rip),%rdi        # 40ff51 <__dso_handle+0x389>
  40745e:	xor    %eax,%eax
  407460:	mov    0x0(%rbp),%esi
  407463:	callq  405180 <aq_printf_inner@plt>
  407468:	add    $0x8,%rsp
  40746c:	lea    0x91dd(%rip),%rdi        # 410650 <__dso_handle+0xa88>
  407473:	xor    %eax,%eax
  407475:	pop    %rbx
  407476:	pop    %rbp
  407477:	pop    %r12
  407479:	pop    %r13
  40747b:	pop    %r14
  40747d:	pop    %r15
  40747f:	jmpq   405180 <aq_printf_inner@plt>
  407484:	nopl   0x0(%rax)
  407488:	lea    0x227311(%rip),%rsi        # 62e7a0 <fil_path>
  40748f:	lea    0x8aca(%rip),%rdi        # 40ff60 <__dso_handle+0x398>
  407496:	xor    %eax,%eax
  407498:	callq  405180 <aq_printf_inner@plt>
  40749d:	xor    %eax,%eax
  40749f:	callq  406590 <db_mdf_exit>
  4074a4:	mov    0x0(%rbp),%rsi
  4074a8:	lea    0x327731(%rip),%r15        # 72ebe0 <db_magic>
  4074af:	lea    0x2272ba(%rip),%r13        # 62e770 <pemnt_magic>
  4074b6:	lea    0x2270d3(%rip),%r12        # 62e590 <level>
  4074bd:	lea    0x327700(%rip),%r11        # 72ebc4 <encrypt_type>
  4074c4:	lea    0x22748d(%rip),%rdx        # 62e958 <encrypt_id>
  4074cb:	mov    0x8(%rsi),%ebp
  4074ce:	mov    0xc(%rsi),%r14d
  4074d2:	mov    0x14(%rsi),%ecx
  4074d5:	mov    0x10(%rsi),%edi
  4074d8:	mov    0x18(%rsi),%r8d
  4074dc:	mov    0x24(%rsi),%r9d
  4074e0:	mov    %r14d,0x0(%r13)
  4074e4:	mov    0x28(%rsi),%r10d
  4074e8:	lea    0x2270a9(%rip),%r14        # 62e598 <type>
  4074ef:	lea    0x32769a(%rip),%r13        # 72eb90 <range>
  4074f6:	mov    %ebp,(%r15)
  4074f9:	lea    0x227094(%rip),%rbp        # 62e594 <compress_lv>
  407500:	mov    0x2c(%rsi),%eax
  407503:	mov    %r10d,(%r11)
  407506:	mov    %ecx,(%r14)
  407509:	mov    0x8a8(%rsi),%r10d
  407510:	lea    0x227449(%rip),%rcx        # 62e960 <bakfile_num>
  407517:	lea    0x327762(%rip),%r11        # 72ec80 <oguid>
  40751e:	mov    %edi,0x0(%r13)
  407522:	mov    %r8d,(%r12)
  407526:	mov    0x64(%rsi),%edi
  407529:	mov    0x68(%rsi),%r8d
  40752d:	mov    %r9d,0x0(%rbp)
  407531:	lea    0x227424(%rip),%r9        # 62e95c <dbfile_num>
  407538:	mov    %eax,(%rdx)
  40753a:	mov    %edi,(%rcx)
  40753c:	lea    0x910d(%rip),%rdi        # 410650 <__dso_handle+0xa88>
  407543:	mov    %r8d,(%r9)
  407546:	mov    %r10d,(%r11)
  407549:	mov    0x8ac(%rsi),%esi
  40754f:	lea    0x227226(%rip),%rax        # 62e77c <sguid>
  407556:	mov    %esi,(%rax)
  407558:	xor    %eax,%eax
  40755a:	callq  405180 <aq_printf_inner@plt>
  40755f:	lea    0x868e(%rip),%rdi        # 40fbf4 <__dso_handle+0x2c>
  407566:	mov    %rbx,%rsi
  407569:	xor    %eax,%eax
  40756b:	callq  405180 <aq_printf_inner@plt>
  407570:	mov    (%r15),%esi
  407573:	lea    0x8927(%rip),%rdi        # 40fea1 <__dso_handle+0x2d9>
  40757a:	xor    %eax,%eax
  40757c:	callq  405180 <aq_printf_inner@plt>
  407581:	mov    (%r14),%esi
  407584:	lea    0x8927(%rip),%rdi        # 40feb2 <__dso_handle+0x2ea>
  40758b:	xor    %eax,%eax
  40758d:	callq  405180 <aq_printf_inner@plt>
  407592:	mov    0x0(%r13),%esi
  407596:	lea    0x8922(%rip),%rdi        # 40febf <__dso_handle+0x2f7>
  40759d:	xor    %eax,%eax
  40759f:	callq  405180 <aq_printf_inner@plt>
  4075a4:	mov    (%r12),%esi
  4075a8:	jmpq   4073b8 <show_bmeta_info+0x158>
  4075ad:	nopl   (%rax)

00000000004075b0 <rlog_process>:
  4075b0:	push   %r15
  4075b2:	push   %r14
  4075b4:	push   %r13
  4075b6:	push   %r12
  4075b8:	push   %rbp
  4075b9:	push   %rbx
  4075ba:	sub    $0x28,%rsp
  4075be:	lea    0x2273bb(%rip),%rax        # 62e980 <bufx>
  4075c5:	lea    0x2271d4(%rip),%rbp        # 62e7a0 <fil_path>
  4075cc:	lea    0x2252b5(%rip),%rbx        # 62c888 <buf>
  4075d3:	add    $0x1ff,%rax
  4075d9:	mov    %rbp,%rdi
  4075dc:	and    $0xfffffffffffffe00,%rax
  4075e2:	mov    %rax,(%rbx)
  4075e5:	callq  405540 <.plt.got>
  4075ea:	test   %eax,%eax
  4075ec:	je     407d84 <rlog_process+0x7d4>
  4075f2:	mov    %rbp,%rdi
  4075f5:	callq  404ef0 <os_file_open_normal@plt>
  4075fa:	lea    0x223e43(%rip),%rsi        # 62b444 <file>
  407601:	cmp    $0xffffffff,%eax
  407604:	mov    %eax,%edi
  407606:	mov    %eax,(%rsi)
  407608:	je     407db2 <rlog_process+0x802>
  40760e:	lea    0x225273(%rip),%r8        # 62c888 <buf>
  407615:	xor    %esi,%esi
  407617:	mov    $0x1000,%ecx
  40761c:	mov    (%r8),%rdx
  40761f:	callq  405350 <os_file_read_by_offset@plt>
  407624:	test   %eax,%eax
  407626:	je     407d69 <rlog_process+0x7b9>
  40762c:	xor    %eax,%eax
  40762e:	callq  4065c0 <show_rlog_info>
  407633:	lea    0x9056(%rip),%rdi        # 410690 <__dso_handle+0xac8>
  40763a:	xor    %eax,%eax
  40763c:	callq  405180 <aq_printf_inner@plt>
  407641:	lea    0x9108(%rip),%rdi        # 410750 <__dso_handle+0xb88>
  407648:	xor    %eax,%eax
  40764a:	callq  405180 <aq_printf_inner@plt>
  40764f:	mov    0x2238f2(%rip),%r12        # 62af48 <stdin@GLIBC_2.2.5>
  407656:	mov    (%r12),%rdi
  40765a:	callq  405160 <fflush@plt>
  40765f:	lea    0x226f5a(%rip),%rbx        # 62e5c0 <org_input>
  407666:	mov    (%r12),%rdx
  40766a:	mov    $0xa,%esi
  40766f:	mov    %rbx,%rdi
  407672:	mov    %rbx,%r14
  407675:	callq  405320 <fgets@plt>
  40767a:	cmpb   $0x20,(%rbx)
  40767d:	jne    40768a <rlog_process+0xda>
  40767f:	nop
  407680:	add    $0x1,%r14
  407684:	cmpb   $0x20,(%r14)
  407688:	je     407680 <rlog_process+0xd0>
  40768a:	mov    %r14,%rdi
  40768d:	callq  404e50 <strlen@plt>
  407692:	test   %eax,%eax
  407694:	je     4076b4 <rlog_process+0x104>
  407696:	mov    %eax,%ecx
  407698:	lea    -0x1(%r14,%rcx,1),%rdi
  40769d:	cmpb   $0x20,(%rdi)
  4076a0:	jne    4076b4 <rlog_process+0x104>
  4076a2:	nopw   0x0(%rax,%rax,1)
  4076a8:	movb   $0x0,(%rdi)
  4076ab:	sub    $0x1,%rdi
  4076af:	cmpb   $0x20,(%rdi)
  4076b2:	je     4076a8 <rlog_process+0xf8>
  4076b4:	lea    0x2251c5(%rip),%rbp        # 62c880 <input>
  4076bb:	nopl   0x0(%rax,%rax,1)
  4076c0:	xor    %esi,%esi
  4076c2:	mov    $0xa,%edx
  4076c7:	mov    %r14,%rdi
  4076ca:	mov    %r14,0x0(%rbp)
  4076ce:	callq  405260 <strtol@plt>
  4076d3:	lea    0x3274f2(%rip),%r9        # 72ebcc <value>
  4076da:	mov    %eax,%r10d
  4076dd:	and    $0xfffffffd,%r10d
  4076e1:	cmp    $0x4,%r10w
  4076e6:	mov    %ax,(%r9)
  4076ea:	je     407bb6 <rlog_process+0x606>
  4076f0:	lea    -0x9(%rax),%r11d
  4076f4:	cmp    $0x4,%r11w
  4076f9:	jbe    407bb6 <rlog_process+0x606>
  4076ff:	lea    -0xf(%rax),%r13d
  407703:	cmp    $0x1,%r13w
  407708:	jbe    407bb6 <rlog_process+0x606>
  40770e:	sub    $0x16,%eax
  407711:	cmp    $0x1,%ax
  407715:	jbe    407bb6 <rlog_process+0x606>
  40771b:	mov    0x0(%rbp),%rcx
  40771f:	movzbl (%rcx),%r13d
  407723:	and    $0xffffffdf,%r13d
  407727:	cmp    $0x51,%r13b
  40772b:	je     407ba7 <rlog_process+0x5f7>
  407731:	lea    0x8886(%rip),%rdi        # 40ffbe <__dso_handle+0x3f6>
  407738:	xor    %eax,%eax
  40773a:	mov    %rbx,%r14
  40773d:	callq  405180 <aq_printf_inner@plt>
  407742:	mov    (%r12),%rdi
  407746:	callq  405160 <fflush@plt>
  40774b:	mov    (%r12),%rdx
  40774f:	mov    $0xa,%esi
  407754:	mov    %rbx,%rdi
  407757:	callq  405320 <fgets@plt>
  40775c:	cmpb   $0x20,(%rbx)
  40775f:	jne    407772 <rlog_process+0x1c2>
  407761:	nopl   0x0(%rax)
  407768:	add    $0x1,%r14
  40776c:	cmpb   $0x20,(%r14)
  407770:	je     407768 <rlog_process+0x1b8>
  407772:	mov    %r14,%rdi
  407775:	callq  404e50 <strlen@plt>
  40777a:	test   %eax,%eax
  40777c:	je     4076c0 <rlog_process+0x110>
  407782:	mov    %eax,%r9d
  407785:	lea    -0x1(%r14,%r9,1),%r10
  40778a:	cmpb   $0x20,(%r10)
  40778e:	jne    4076c0 <rlog_process+0x110>
  407794:	nopl   0x0(%rax)
  407798:	movb   $0x0,(%r10)
  40779c:	sub    $0x1,%r10
  4077a0:	cmpb   $0x20,(%r10)
  4077a4:	je     407798 <rlog_process+0x1e8>
  4077a6:	jmpq   4076c0 <rlog_process+0x110>
  4077ab:	lea    0x3273e2(%rip),%rdi        # 72eb94 <n_apply_ep>
  4077b2:	lea    0x2250cf(%rip),%r14        # 62c888 <buf>
  4077b9:	movzbl (%rdi),%r10d
  4077bd:	movzbl 0x0(%r13),%r13d
  4077c2:	mov    (%r14),%rax
  4077c5:	test   %r10b,%r10b
  4077c8:	mov    %r13b,0x94(%rax)
  4077cf:	je     407aea <rlog_process+0x53a>
  4077d5:	lea    0x327424(%rip),%r11        # 72ec00 <pkg_seq_arr>
  4077dc:	mov    (%r11),%rsi
  4077df:	mov    %esi,0x9d(%rax)
  4077e5:	sar    $0x20,%rsi
  4077e9:	cmp    $0x1,%r10b
  4077ed:	mov    %si,0xa1(%rax)
  4077f4:	jbe    4081b0 <rlog_process+0xc00>
  4077fa:	mov    0x8(%r11),%r8
  4077fe:	mov    %r8d,0xa3(%rax)
  407805:	sar    $0x20,%r8
  407809:	cmp    $0x2,%r10b
  40780d:	mov    %r8w,0xa7(%rax)
  407815:	jbe    4079c3 <rlog_process+0x413>
  40781b:	mov    0x10(%r11),%rcx
  40781f:	mov    %ecx,0xa9(%rax)
  407825:	sar    $0x20,%rcx
  407829:	cmp    $0x3,%r10b
  40782d:	mov    %cx,0xad(%rax)
  407834:	jbe    4079c3 <rlog_process+0x413>
  40783a:	mov    0x18(%r11),%r9
  40783e:	mov    %r9d,0xaf(%rax)
  407845:	sar    $0x20,%r9
  407849:	cmp    $0x4,%r10b
  40784d:	mov    %r9w,0xb3(%rax)
  407855:	jbe    4079c3 <rlog_process+0x413>
  40785b:	mov    0x20(%r11),%rdi
  40785f:	mov    %edi,0xb5(%rax)
  407865:	sar    $0x20,%rdi
  407869:	cmp    $0x5,%r10b
  40786d:	mov    %di,0xb9(%rax)
  407874:	jbe    4079c3 <rlog_process+0x413>
  40787a:	mov    0x28(%r11),%r14
  40787e:	mov    %r14d,0xbb(%rax)
  407885:	sar    $0x20,%r14
  407889:	cmp    $0x6,%r10b
  40788d:	mov    %r14w,0xbf(%rax)
  407895:	jbe    4079c3 <rlog_process+0x413>
  40789b:	mov    0x30(%r11),%r13
  40789f:	mov    %r13d,0xc1(%rax)
  4078a6:	sar    $0x20,%r13
  4078aa:	cmp    $0x7,%r10b
  4078ae:	mov    %r13w,0xc5(%rax)
  4078b6:	jbe    4079c3 <rlog_process+0x413>
  4078bc:	mov    0x38(%r11),%rsi
  4078c0:	mov    %esi,0xc7(%rax)
  4078c6:	sar    $0x20,%rsi
  4078ca:	cmp    $0x8,%r10b
  4078ce:	mov    %si,0xcb(%rax)
  4078d5:	jbe    4079c3 <rlog_process+0x413>
  4078db:	mov    0x40(%r11),%r15
  4078df:	mov    %r15d,0xcd(%rax)
  4078e6:	sar    $0x20,%r15
  4078ea:	cmp    $0x9,%r10b
  4078ee:	mov    %r15w,0xd1(%rax)
  4078f6:	jbe    4079c3 <rlog_process+0x413>
  4078fc:	mov    0x48(%r11),%rdx
  407900:	mov    %edx,0xd3(%rax)
  407906:	sar    $0x20,%rdx
  40790a:	cmp    $0xa,%r10b
  40790e:	mov    %dx,0xd7(%rax)
  407915:	jbe    4079c3 <rlog_process+0x413>
  40791b:	mov    0x50(%r11),%r8
  40791f:	mov    %r8d,0xd9(%rax)
  407926:	sar    $0x20,%r8
  40792a:	cmp    $0xb,%r10b
  40792e:	mov    %r8w,0xdd(%rax)
  407936:	jbe    4079c3 <rlog_process+0x413>
  40793c:	mov    0x58(%r11),%rcx
  407940:	mov    %ecx,0xdf(%rax)
  407946:	sar    $0x20,%rcx
  40794a:	cmp    $0xc,%r10b
  40794e:	mov    %cx,0xe3(%rax)
  407955:	jbe    4079c3 <rlog_process+0x413>
  407957:	mov    0x60(%r11),%r9
  40795b:	mov    %r9d,0xe5(%rax)
  407962:	sar    $0x20,%r9
  407966:	cmp    $0xd,%r10b
  40796a:	mov    %r9w,0xe9(%rax)
  407972:	jbe    4079c3 <rlog_process+0x413>
  407974:	mov    0x68(%r11),%rdi
  407978:	mov    %edi,0xeb(%rax)
  40797e:	sar    $0x20,%rdi
  407982:	cmp    $0xe,%r10b
  407986:	mov    %di,0xef(%rax)
  40798d:	jbe    4079c3 <rlog_process+0x413>
  40798f:	mov    0x70(%r11),%r14
  407993:	mov    %r14d,0xf1(%rax)
  40799a:	sar    $0x20,%r14
  40799e:	cmp    $0xf,%r10b
  4079a2:	mov    %r14w,0xf5(%rax)
  4079aa:	jbe    4079c3 <rlog_process+0x413>
  4079ac:	mov    0x78(%r11),%r11
  4079b0:	mov    %r11d,0xf7(%rax)
  4079b7:	sar    $0x20,%r11
  4079bb:	mov    %r11w,0xfb(%rax)
  4079c3:	lea    0x226ef6(%rip),%r13        # 62e8c0 <apply_lsn_arr>
  4079ca:	cmp    $0x2,%r10b
  4079ce:	mov    0x0(%r13),%rsi
  4079d2:	mov    0x8(%r13),%r15
  4079d6:	mov    %rsi,0xfd(%rax)
  4079dd:	mov    %r15,0x105(%rax)
  4079e4:	jbe    407aea <rlog_process+0x53a>
  4079ea:	mov    0x10(%r13),%rdx
  4079ee:	cmp    $0x3,%r10b
  4079f2:	mov    %rdx,0x10d(%rax)
  4079f9:	jbe    407aea <rlog_process+0x53a>
  4079ff:	mov    0x18(%r13),%r8
  407a03:	cmp    $0x4,%r10b
  407a07:	mov    %r8,0x115(%rax)
  407a0e:	jbe    407aea <rlog_process+0x53a>
  407a14:	mov    0x20(%r13),%rcx
  407a18:	cmp    $0x5,%r10b
  407a1c:	mov    %rcx,0x11d(%rax)
  407a23:	jbe    407aea <rlog_process+0x53a>
  407a29:	mov    0x28(%r13),%r9
  407a2d:	cmp    $0x6,%r10b
  407a31:	mov    %r9,0x125(%rax)
  407a38:	jbe    407aea <rlog_process+0x53a>
  407a3e:	mov    0x30(%r13),%rdi
  407a42:	cmp    $0x7,%r10b
  407a46:	mov    %rdi,0x12d(%rax)
  407a4d:	jbe    407aea <rlog_process+0x53a>
  407a53:	mov    0x38(%r13),%r14
  407a57:	cmp    $0x8,%r10b
  407a5b:	mov    %r14,0x135(%rax)
  407a62:	jbe    407aea <rlog_process+0x53a>
  407a68:	mov    0x40(%r13),%r11
  407a6c:	cmp    $0x9,%r10b
  407a70:	mov    %r11,0x13d(%rax)
  407a77:	jbe    407aea <rlog_process+0x53a>
  407a79:	mov    0x48(%r13),%rsi
  407a7d:	cmp    $0xa,%r10b
  407a81:	mov    %rsi,0x145(%rax)
  407a88:	jbe    407aea <rlog_process+0x53a>
  407a8a:	mov    0x50(%r13),%r15
  407a8e:	cmp    $0xb,%r10b
  407a92:	mov    %r15,0x14d(%rax)
  407a99:	jbe    407aea <rlog_process+0x53a>
  407a9b:	mov    0x58(%r13),%rdx
  407a9f:	cmp    $0xc,%r10b
  407aa3:	mov    %rdx,0x155(%rax)
  407aaa:	jbe    407aea <rlog_process+0x53a>
  407aac:	mov    0x60(%r13),%r8
  407ab0:	cmp    $0xd,%r10b
  407ab4:	mov    %r8,0x15d(%rax)
  407abb:	jbe    407aea <rlog_process+0x53a>
  407abd:	mov    0x68(%r13),%rcx
  407ac1:	cmp    $0xe,%r10b
  407ac5:	mov    %rcx,0x165(%rax)
  407acc:	jbe    407aea <rlog_process+0x53a>
  407ace:	mov    0x70(%r13),%r9
  407ad2:	cmp    $0xf,%r10b
  407ad6:	mov    %r9,0x16d(%rax)
  407add:	jbe    407aea <rlog_process+0x53a>
  407adf:	mov    0x78(%r13),%r10
  407ae3:	mov    %r10,0x175(%rax)
  407aea:	lea    0x1c(%rsp),%rdx
  407aef:	lea    0xe(%rax),%rdi
  407af3:	mov    $0x1f2,%esi
  407af8:	movl   $0x0,0x1c(%rsp)
  407b00:	callq  404e40 <rfil_chksum_calc@plt>
  407b05:	lea    0x224d7c(%rip),%rax        # 62c888 <buf>
  407b0c:	mov    0x1c(%rsp),%esi
  407b10:	mov    (%rax),%r11
  407b13:	xor    %eax,%eax
  407b15:	mov    %esi,0xa(%r11)
  407b19:	callq  4065c0 <show_rlog_info>
  407b1e:	lea    0x8d0b(%rip),%rdi        # 410830 <__dso_handle+0xc68>
  407b25:	xor    %eax,%eax
  407b27:	callq  405180 <aq_printf_inner@plt>
  407b2c:	mov    (%r12),%rdi
  407b30:	callq  405160 <fflush@plt>
  407b35:	mov    (%r12),%rdx
  407b39:	mov    $0x2,%esi
  407b3e:	mov    %rbx,%rdi
  407b41:	callq  405320 <fgets@plt>
  407b46:	cmpb   $0x20,(%rbx)
  407b49:	jne    407b59 <rlog_process+0x5a9>
  407b4b:	nopl   0x0(%rax,%rax,1)
  407b50:	add    $0x1,%rbx
  407b54:	cmpb   $0x20,(%rbx)
  407b57:	je     407b50 <rlog_process+0x5a0>
  407b59:	mov    %rbx,%rdi
  407b5c:	callq  404e50 <strlen@plt>
  407b61:	test   %eax,%eax
  407b63:	je     407b86 <rlog_process+0x5d6>
  407b65:	mov    %eax,%r12d
  407b68:	lea    -0x1(%rbx,%r12,1),%r15
  407b6d:	cmpb   $0x20,(%r15)
  407b71:	jne    407b86 <rlog_process+0x5d6>
  407b73:	nopl   0x0(%rax,%rax,1)
  407b78:	movb   $0x0,(%r15)
  407b7c:	sub    $0x1,%r15
  407b80:	cmpb   $0x20,(%r15)
  407b84:	je     407b78 <rlog_process+0x5c8>
  407b86:	mov    %rbx,0x0(%rbp)
  407b8a:	movzbl (%rbx),%ebx
  407b8d:	and    $0xffffffdf,%ebx
  407b90:	cmp    $0x59,%bl
  407b93:	je     407d33 <rlog_process+0x783>
  407b99:	lea    0x2238a4(%rip),%rdx        # 62b444 <file>
  407ba0:	mov    (%rdx),%edi
  407ba2:	callq  405120 <os_file_close@plt>
  407ba7:	add    $0x28,%rsp
  407bab:	pop    %rbx
  407bac:	pop    %rbp
  407bad:	pop    %r12
  407baf:	pop    %r13
  407bb1:	pop    %r14
  407bb3:	pop    %r15
  407bb5:	retq   
  407bb6:	lea    0x226bc3(%rip),%r13        # 62e780 <value32>
  407bbd:	lea    0x22667c(%rip),%r14        # 62e240 <value64>
  407bc4:	nopl   0x0(%rax)
  407bc8:	lea    0x840a(%rip),%rdi        # 40ffd9 <__dso_handle+0x411>
  407bcf:	xor    %eax,%eax
  407bd1:	mov    %rbx,%r15
  407bd4:	callq  405180 <aq_printf_inner@plt>
  407bd9:	mov    (%r12),%rdi
  407bdd:	callq  405160 <fflush@plt>
  407be2:	mov    (%r12),%rdx
  407be6:	mov    $0x80,%esi
  407beb:	mov    %rbx,%rdi
  407bee:	callq  405320 <fgets@plt>
  407bf3:	cmpb   $0x20,(%rbx)
  407bf6:	jne    407c0a <rlog_process+0x65a>
  407bf8:	nopl   0x0(%rax,%rax,1)
  407c00:	add    $0x1,%r15
  407c04:	cmpb   $0x20,(%r15)
  407c08:	je     407c00 <rlog_process+0x650>
  407c0a:	mov    %r15,%rdi
  407c0d:	callq  404e50 <strlen@plt>
  407c12:	test   %eax,%eax
  407c14:	je     407c34 <rlog_process+0x684>
  407c16:	mov    %eax,%eax
  407c18:	lea    -0x1(%r15,%rax,1),%rsi
  407c1d:	cmpb   $0x20,(%rsi)
  407c20:	jne    407c34 <rlog_process+0x684>
  407c22:	nopw   0x0(%rax,%rax,1)
  407c28:	movb   $0x0,(%rsi)
  407c2b:	sub    $0x1,%rsi
  407c2f:	cmpb   $0x20,(%rsi)
  407c32:	je     407c28 <rlog_process+0x678>
  407c34:	mov    %r15,%rdi
  407c37:	mov    %r15,0x0(%rbp)
  407c3b:	callq  404e50 <strlen@plt>
  407c40:	xor    %edx,%edx
  407c42:	xor    %esi,%esi
  407c44:	mov    %r15,%rdi
  407c47:	movb   $0x0,-0x1(%r15,%rax,1)
  407c4d:	callq  404dd0 <strtoul@plt>
  407c52:	mov    0x0(%rbp),%rdi
  407c56:	mov    $0xa,%edx
  407c5b:	xor    %esi,%esi
  407c5d:	mov    %eax,0x0(%r13)
  407c61:	callq  404d30 <strtoll@plt>
  407c66:	mov    0x0(%rbp),%rdi
  407c6a:	mov    %rax,(%r14)
  407c6d:	callq  4051d0 <utl_is_integer@plt>
  407c72:	lea    0x326f53(%rip),%rdx        # 72ebcc <value>
  407c79:	movzwl (%rdx),%r8d
  407c7d:	cmp    $0x6,%r8w
  407c82:	je     407ce8 <rlog_process+0x738>
  407c84:	cmp    $0x4,%r8w
  407c89:	je     407cc0 <rlog_process+0x710>
  407c8b:	cmp    $0x9,%r8w
  407c90:	jne    407e2a <rlog_process+0x87a>
  407c96:	test   %eax,%eax
  407c98:	je     407ca4 <rlog_process+0x6f4>
  407c9a:	cmpq   $0x0,(%r14)
  407c9e:	jne    407def <rlog_process+0x83f>
  407ca4:	lea    0x8344(%rip),%rdi        # 40ffef <__dso_handle+0x427>
  407cab:	xor    %eax,%eax
  407cad:	callq  405180 <aq_printf_inner@plt>
  407cb2:	jmpq   407bc8 <rlog_process+0x618>
  407cb7:	nopw   0x0(%rax,%rax,1)
  407cc0:	test   %eax,%eax
  407cc2:	je     407ccf <rlog_process+0x71f>
  407cc4:	cmpl   $0x1,0x0(%r13)
  407cc9:	jbe    407dd8 <rlog_process+0x828>
  407ccf:	lea    0x8aba(%rip),%rdi        # 410790 <__dso_handle+0xbc8>
  407cd6:	xor    %eax,%eax
  407cd8:	callq  405180 <aq_printf_inner@plt>
  407cdd:	jmpq   407bc8 <rlog_process+0x618>
  407ce2:	nopw   0x0(%rax,%rax,1)
  407ce8:	mov    0x0(%rbp),%rcx
  407cec:	cmpb   $0x2d,(%rcx)
  407cef:	je     407d20 <rlog_process+0x770>
  407cf1:	test   %eax,%eax
  407cf3:	je     407d20 <rlog_process+0x770>
  407cf5:	mov    0x0(%r13),%r9d
  407cf9:	sub    $0x1,%r9d
  407cfd:	cmp    $0xfffffffd,%r9d
  407d01:	ja     407d20 <rlog_process+0x770>
  407d03:	lea    0x224b7e(%rip),%r10        # 62c888 <buf>
  407d0a:	mov    0x0(%r13),%edi
  407d0e:	mov    (%r10),%rax
  407d11:	mov    %edi,0x16(%rax)
  407d14:	jmpq   407aea <rlog_process+0x53a>
  407d19:	nopl   0x0(%rax)
  407d20:	lea    0x8a91(%rip),%rdi        # 4107b8 <__dso_handle+0xbf0>
  407d27:	xor    %eax,%eax
  407d29:	callq  405180 <aq_printf_inner@plt>
  407d2e:	jmpq   407bc8 <rlog_process+0x618>
  407d33:	lea    0x224b4e(%rip),%rbp        # 62c888 <buf>
  407d3a:	lea    0x223703(%rip),%r8        # 62b444 <file>
  407d41:	xor    %esi,%esi
  407d43:	mov    $0x1000,%ecx
  407d48:	mov    0x0(%rbp),%rdx
  407d4c:	mov    (%r8),%edi
  407d4f:	callq  404ee0 <os_file_write_by_offset@plt>
  407d54:	test   %eax,%eax
  407d56:	jne    407d9f <rlog_process+0x7ef>
  407d58:	lea    0x82e0(%rip),%rdi        # 41003f <__dso_handle+0x477>
  407d5f:	callq  405180 <aq_printf_inner@plt>
  407d64:	jmpq   407b99 <rlog_process+0x5e9>
  407d69:	lea    0x8239(%rip),%rdi        # 40ffa9 <__dso_handle+0x3e1>
  407d70:	mov    %rbp,%rsi
  407d73:	callq  405180 <aq_printf_inner@plt>
  407d78:	xor    %eax,%eax
  407d7a:	callq  406590 <db_mdf_exit>
  407d7f:	jmpq   40762c <rlog_process+0x7c>
  407d84:	lea    0x81f2(%rip),%rdi        # 40ff7d <__dso_handle+0x3b5>
  407d8b:	mov    %rbp,%rsi
  407d8e:	callq  405180 <aq_printf_inner@plt>
  407d93:	xor    %eax,%eax
  407d95:	callq  406590 <db_mdf_exit>
  407d9a:	jmpq   4075f2 <rlog_process+0x42>
  407d9f:	lea    0x82ae(%rip),%rdi        # 410054 <__dso_handle+0x48c>
  407da6:	xor    %eax,%eax
  407da8:	callq  405180 <aq_printf_inner@plt>
  407dad:	jmpq   407b99 <rlog_process+0x5e9>
  407db2:	lea    0x81db(%rip),%rdi        # 40ff94 <__dso_handle+0x3cc>
  407db9:	mov    %rbp,%rsi
  407dbc:	xor    %eax,%eax
  407dbe:	callq  405180 <aq_printf_inner@plt>
  407dc3:	xor    %eax,%eax
  407dc5:	callq  406590 <db_mdf_exit>
  407dca:	lea    0x223673(%rip),%rdx        # 62b444 <file>
  407dd1:	mov    (%rdx),%edi
  407dd3:	jmpq   40760e <rlog_process+0x5e>
  407dd8:	lea    0x224aa9(%rip),%rdx        # 62c888 <buf>
  407ddf:	mov    0x0(%r13),%r8d
  407de3:	mov    (%rdx),%rax
  407de6:	mov    %r8d,0xe(%rax)
  407dea:	jmpq   407aea <rlog_process+0x53a>
  407def:	lea    0x226b52(%rip),%r11        # 62e948 <sta>
  407df6:	mov    (%r11),%esi
  407df9:	test   %esi,%esi
  407dfb:	je     407e13 <rlog_process+0x863>
  407dfd:	lea    0x224a84(%rip),%r15        # 62c888 <buf>
  407e04:	mov    (%r14),%r14
  407e07:	mov    (%r15),%rax
  407e0a:	mov    %r14,0x1a(%rax)
  407e0e:	jmpq   407aea <rlog_process+0x53a>
  407e13:	lea    0x89d6(%rip),%rdi        # 4107f0 <__dso_handle+0xc28>
  407e1a:	xor    %eax,%eax
  407e1c:	callq  405180 <aq_printf_inner@plt>
  407e21:	xor    %eax,%eax
  407e23:	callq  406590 <db_mdf_exit>
  407e28:	jmp    407dfd <rlog_process+0x84d>
  407e2a:	cmp    $0x17,%r8w
  407e2f:	jne    407ffd <rlog_process+0xa4d>
  407e35:	mov    0x0(%r13),%r8d
  407e39:	lea    0x326d54(%rip),%rdi        # 72eb94 <n_apply_ep>
  407e40:	test   %r8d,%r8d
  407e43:	mov    %r8b,(%rdi)
  407e46:	je     4077b2 <rlog_process+0x202>
  407e4c:	movb   $0x0,0xf(%rsp)
  407e51:	xor    %r15d,%r15d
  407e54:	nopl   0x0(%rax)
  407e58:	lea    0x81ae(%rip),%rdi        # 41000d <__dso_handle+0x445>
  407e5f:	mov    %r15d,%esi
  407e62:	xor    %eax,%eax
  407e64:	callq  405180 <aq_printf_inner@plt>
  407e69:	mov    (%r12),%rdi
  407e6d:	callq  405160 <fflush@plt>
  407e72:	mov    (%r12),%rdx
  407e76:	mov    $0x80,%esi
  407e7b:	mov    %rbx,%rdi
  407e7e:	callq  405320 <fgets@plt>
  407e83:	cmpb   $0x20,(%rbx)
  407e86:	mov    %rbx,%rcx
  407e89:	jne    407e99 <rlog_process+0x8e9>
  407e8b:	nopl   0x0(%rax,%rax,1)
  407e90:	add    $0x1,%rcx
  407e94:	cmpb   $0x20,(%rcx)
  407e97:	je     407e90 <rlog_process+0x8e0>
  407e99:	mov    %rcx,%rdi
  407e9c:	mov    %rcx,(%rsp)
  407ea0:	callq  404e50 <strlen@plt>
  407ea5:	test   %eax,%eax
  407ea7:	mov    (%rsp),%r9
  407eab:	je     407ece <rlog_process+0x91e>
  407ead:	mov    %eax,%edi
  407eaf:	lea    -0x1(%r9,%rdi,1),%r10
  407eb4:	cmpb   $0x20,(%r10)
  407eb8:	jne    407ece <rlog_process+0x91e>
  407eba:	nopw   0x0(%rax,%rax,1)
  407ec0:	movb   $0x0,(%r10)
  407ec4:	sub    $0x1,%r10
  407ec8:	cmpb   $0x20,(%r10)
  407ecc:	je     407ec0 <rlog_process+0x910>
  407ece:	mov    %r9,%rdi
  407ed1:	mov    %r9,0x0(%rbp)
  407ed5:	mov    %r9,(%rsp)
  407ed9:	callq  404e50 <strlen@plt>
  407ede:	mov    (%rsp),%r11
  407ee2:	xor    %esi,%esi
  407ee4:	mov    $0xa,%edx
  407ee9:	movslq %r15d,%r15
  407eec:	movb   $0x0,-0x1(%r11,%rax,1)
  407ef2:	mov    %r11,%rdi
  407ef5:	callq  404d30 <strtoll@plt>
  407efa:	lea    0x326cff(%rip),%rsi        # 72ec00 <pkg_seq_arr>
  407f01:	addb   $0x1,0xf(%rsp)
  407f06:	movzbl 0xf(%rsp),%edx
  407f0b:	mov    %rax,(%rsi,%r15,8)
  407f0f:	mov    0x0(%r13),%eax
  407f13:	mov    %edx,%r15d
  407f16:	cmp    %eax,%edx
  407f18:	jb     407e58 <rlog_process+0x8a8>
  407f1e:	test   %eax,%eax
  407f20:	je     407ff2 <rlog_process+0xa42>
  407f26:	movb   $0x0,0xf(%rsp)
  407f2b:	xor    %r15d,%r15d
  407f2e:	xchg   %ax,%ax
  407f30:	lea    0x80ee(%rip),%rdi        # 410025 <__dso_handle+0x45d>
  407f37:	mov    %r15d,%esi
  407f3a:	xor    %eax,%eax
  407f3c:	callq  405180 <aq_printf_inner@plt>
  407f41:	mov    (%r12),%rdi
  407f45:	callq  405160 <fflush@plt>
  407f4a:	mov    (%r12),%rdx
  407f4e:	mov    $0x80,%esi
  407f53:	mov    %rbx,%rdi
  407f56:	callq  405320 <fgets@plt>
  407f5b:	cmpb   $0x20,(%rbx)
  407f5e:	mov    %rbx,%r8
  407f61:	jne    407f72 <rlog_process+0x9c2>
  407f63:	nopl   0x0(%rax,%rax,1)
  407f68:	add    $0x1,%r8
  407f6c:	cmpb   $0x20,(%r8)
  407f70:	je     407f68 <rlog_process+0x9b8>
  407f72:	mov    %r8,%rdi
  407f75:	mov    %r8,(%rsp)
  407f79:	callq  404e50 <strlen@plt>
  407f7e:	test   %eax,%eax
  407f80:	mov    (%rsp),%rcx
  407f84:	je     407fa4 <rlog_process+0x9f4>
  407f86:	mov    %eax,%r9d
  407f89:	lea    -0x1(%rcx,%r9,1),%rdi
  407f8e:	cmpb   $0x20,(%rdi)
  407f91:	jne    407fa4 <rlog_process+0x9f4>
  407f93:	nopl   0x0(%rax,%rax,1)
  407f98:	movb   $0x0,(%rdi)
  407f9b:	sub    $0x1,%rdi
  407f9f:	cmpb   $0x20,(%rdi)
  407fa2:	je     407f98 <rlog_process+0x9e8>
  407fa4:	mov    %rcx,%rdi
  407fa7:	mov    %rcx,0x0(%rbp)
  407fab:	mov    %rcx,(%rsp)
  407faf:	callq  404e50 <strlen@plt>
  407fb4:	mov    (%rsp),%r10
  407fb8:	xor    %esi,%esi
  407fba:	mov    $0xa,%edx
  407fbf:	movb   $0x0,-0x1(%r10,%rax,1)
  407fc5:	mov    %r10,%rdi
  407fc8:	callq  404d30 <strtoll@plt>
  407fcd:	lea    0x2268ec(%rip),%rsi        # 62e8c0 <apply_lsn_arr>
  407fd4:	movslq %r15d,%r11
  407fd7:	addb   $0x1,0xf(%rsp)
  407fdc:	mov    %rax,(%rsi,%r11,8)
  407fe0:	movzbl 0xf(%rsp),%eax
  407fe5:	cmp    0x0(%r13),%eax
  407fe9:	mov    %eax,%r15d
  407fec:	jb     407f30 <rlog_process+0x980>
  407ff2:	lea    0x326bd3(%rip),%rdx        # 72ebcc <value>
  407ff9:	movzwl (%rdx),%r8d
  407ffd:	cmp    $0x17,%r8w
  408002:	ja     408036 <rlog_process+0xa86>
  408004:	lea    0x9935(%rip),%rcx        # 411940 <__dso_handle+0x1d78>
  40800b:	movslq (%rcx,%r8,4),%r9
  40800f:	add    %r9,%rcx
  408012:	jmpq   *%rcx
  408014:	nopl   0x0(%rax)
  408018:	mov    0x0(%rbp),%r10
  40801c:	lea    0x224865(%rip),%rcx        # 62c888 <buf>
  408023:	mov    (%r10),%eax
  408026:	mov    (%rcx),%r9
  408029:	mov    %eax,(%r9)
  40802c:	movzwl 0x4(%r10),%r13d
  408031:	mov    %r13w,0x4(%r9)
  408036:	lea    0x22484b(%rip),%rdi        # 62c888 <buf>
  40803d:	mov    (%rdi),%rax
  408040:	jmpq   407aea <rlog_process+0x53a>
  408045:	lea    0x22483c(%rip),%rax        # 62c888 <buf>
  40804c:	mov    0x0(%r13),%r13d
  408050:	mov    (%rax),%rax
  408053:	mov    %r13d,0x90(%rax)
  40805a:	jmpq   407aea <rlog_process+0x53a>
  40805f:	lea    0x224822(%rip),%rdi        # 62c888 <buf>
  408066:	mov    0x0(%r13),%r14d
  40806a:	mov    (%rdi),%rax
  40806d:	mov    %r14d,0x80c(%rax)
  408074:	jmpq   407aea <rlog_process+0x53a>
  408079:	lea    0x224808(%rip),%r11        # 62c888 <buf>
  408080:	mov    (%r14),%rsi
  408083:	mov    (%r11),%rax
  408086:	mov    %rsi,0x815(%rax)
  40808d:	jmpq   407aea <rlog_process+0x53a>
  408092:	lea    0x2247ef(%rip),%r15        # 62c888 <buf>
  408099:	mov    (%r14),%rdx
  40809c:	mov    (%r15),%rax
  40809f:	mov    %rdx,0x800(%rax)
  4080a6:	jmpq   407aea <rlog_process+0x53a>
  4080ab:	lea    0x2247d6(%rip),%r8        # 62c888 <buf>
  4080b2:	mov    (%r14),%rcx
  4080b5:	mov    (%r8),%rax
  4080b8:	mov    %rcx,0x6f(%rax)
  4080bc:	jmpq   407aea <rlog_process+0x53a>
  4080c1:	lea    0x2247c0(%rip),%r9        # 62c888 <buf>
  4080c8:	mov    (%r14),%r10
  4080cb:	mov    (%r9),%rax
  4080ce:	mov    %r10,0x67(%rax)
  4080d2:	jmpq   407aea <rlog_process+0x53a>
  4080d7:	lea    0x2247aa(%rip),%rax        # 62c888 <buf>
  4080de:	mov    0x0(%r13),%r13d
  4080e2:	mov    (%rax),%rax
  4080e5:	mov    %r13d,0x5e(%rax)
  4080e9:	jmpq   407aea <rlog_process+0x53a>
  4080ee:	lea    0x224793(%rip),%rdi        # 62c888 <buf>
  4080f5:	mov    0x0(%r13),%r14d
  4080f9:	mov    (%rdi),%rax
  4080fc:	mov    %r14d,0x5a(%rax)
  408100:	jmpq   407aea <rlog_process+0x53a>
  408105:	lea    0x22477c(%rip),%r11        # 62c888 <buf>
  40810c:	mov    (%r14),%rsi
  40810f:	mov    (%r11),%rax
  408112:	mov    %rsi,0x24(%rax)
  408116:	jmpq   407aea <rlog_process+0x53a>
  40811b:	lea    0x224766(%rip),%r15        # 62c888 <buf>
  408122:	movzwl 0x0(%r13),%edx
  408127:	mov    (%r15),%rax
  40812a:	mov    %dx,0x22(%rax)
  40812e:	jmpq   407aea <rlog_process+0x53a>
  408133:	lea    0x22474e(%rip),%r8        # 62c888 <buf>
  40813a:	mov    (%r14),%rcx
  40813d:	mov    (%r8),%rax
  408140:	mov    %rcx,0x34(%rax)
  408144:	jmpq   407aea <rlog_process+0x53a>
  408149:	lea    0x224738(%rip),%r9        # 62c888 <buf>
  408150:	mov    (%r14),%r10
  408153:	mov    (%r9),%rax
  408156:	mov    %r10,0x2c(%rax)
  40815a:	jmpq   407aea <rlog_process+0x53a>
  40815f:	lea    0x224722(%rip),%rax        # 62c888 <buf>
  408166:	mov    0x0(%r13),%r13d
  40816a:	mov    (%rax),%rax
  40816d:	mov    %r13d,0x12(%rax)
  408171:	jmpq   407aea <rlog_process+0x53a>
  408176:	lea    0x22470b(%rip),%rdi        # 62c888 <buf>
  40817d:	mov    0x0(%r13),%r14d
  408181:	mov    (%rdi),%rax
  408184:	mov    %r14d,0xa(%rax)
  408188:	jmpq   407aea <rlog_process+0x53a>
  40818d:	mov    0x0(%rbp),%r15
  408191:	lea    0x2246f0(%rip),%r11        # 62c888 <buf>
  408198:	lea    0x2246e9(%rip),%r8        # 62c888 <buf>
  40819f:	mov    (%r11),%rsi
  4081a2:	mov    (%r15),%edx
  4081a5:	mov    %edx,0x6(%rsi)
  4081a8:	mov    (%r8),%rax
  4081ab:	jmpq   407aea <rlog_process+0x53a>
  4081b0:	lea    0x226709(%rip),%r15        # 62e8c0 <apply_lsn_arr>
  4081b7:	mov    (%r15),%rdx
  4081ba:	mov    %rdx,0xfd(%rax)
  4081c1:	jmpq   407aea <rlog_process+0x53a>
  4081c6:	nopw   %cs:0x0(%rax,%rax,1)

00000000004081d0 <rlog_degrade>:
  4081d0:	push   %r13
  4081d2:	push   %r12
  4081d4:	mov    %rdi,%r12
  4081d7:	push   %rbp
  4081d8:	push   %rbx
  4081d9:	sub    $0x18,%rsp
  4081dd:	callq  405540 <.plt.got>
  4081e2:	test   %eax,%eax
  4081e4:	je     408710 <rlog_degrade+0x540>
  4081ea:	mov    %r12,%rdi
  4081ed:	callq  404ef0 <os_file_open_normal@plt>
  4081f2:	lea    0x22324b(%rip),%rbp        # 62b444 <file>
  4081f9:	cmp    $0xffffffff,%eax
  4081fc:	mov    %eax,0x0(%rbp)
  4081ff:	je     4087c0 <rlog_degrade+0x5f0>
  408205:	lea    0x226774(%rip),%rax        # 62e980 <bufx>
  40820c:	lea    0x224675(%rip),%rbx        # 62c888 <buf>
  408213:	mov    $0x240,%ecx
  408218:	xor    %esi,%esi
  40821a:	lea    0x1ff(%rax),%rdx
  408221:	xor    %eax,%eax
  408223:	and    $0xfffffffffffffe00,%rdx
  40822a:	mov    %rdx,%rdi
  40822d:	mov    %rdx,(%rbx)
  408230:	rep stos %rax,%es:(%rdi)
  408233:	mov    (%rbx),%rdx
  408236:	mov    0x0(%rbp),%edi
  408239:	mov    $0x1000,%cx
  40823d:	callq  405350 <os_file_read_by_offset@plt>
  408242:	test   %eax,%eax
  408244:	je     408730 <rlog_degrade+0x560>
  40824a:	mov    (%rbx),%rdi
  40824d:	mov    %rsp,%rsi
  408250:	callq  404df0 <rfil_hdr_get_ver@plt>
  408255:	mov    %rsp,%rdi
  408258:	callq  4050a0 <rfil_ver_to_number@plt>
  40825d:	cmp    $0x7006,%eax
  408262:	jne    4085b0 <rlog_degrade+0x3e0>
  408268:	mov    (%rbx),%rdi
  40826b:	callq  405480 <rfil_hdr_get_filid@plt>
  408270:	mov    (%rbx),%rdi
  408273:	mov    %eax,%r13d
  408276:	callq  4051c0 <rfil_hdr_get_status@plt>
  40827b:	cmp    $0x1,%eax
  40827e:	jne    408750 <rlog_degrade+0x580>
  408284:	mov    (%rbx),%rdi
  408287:	callq  405140 <rfil_hdr_get_n_apply_ep@plt>
  40828c:	test   %al,%al
  40828e:	jne    408780 <rlog_degrade+0x5b0>
  408294:	mov    (%rbx),%rdi
  408297:	lea    0x7de8(%rip),%rsi        # 410086 <__dso_handle+0x4be>
  40829e:	callq  405010 <rfil_hdr_set_ver@plt>
  4082a3:	mov    (%rbx),%rdi
  4082a6:	xor    %esi,%esi
  4082a8:	callq  4050c0 <rfil_hdr_set_chksum@plt>
  4082ad:	mov    (%rbx),%rdi
  4082b0:	xor    %esi,%esi
  4082b2:	callq  404e20 <rfil_hdr_set_ckpt_lsn_fil@plt>
  4082b7:	mov    (%rbx),%rdi
  4082ba:	mov    $0x1000,%esi
  4082bf:	callq  405270 <rfil_hdr_set_ckpt_lsn_off@plt>
  4082c4:	mov    (%rbx),%rdi
  4082c7:	mov    $0x1000,%esi
  4082cc:	callq  404f40 <rfil_hdr_set_free@plt>
  4082d1:	mov    (%rbx),%rdi
  4082d4:	xor    %esi,%esi
  4082d6:	movq   $0x0,0x3c(%rdi)
  4082de:	callq  404d80 <rfil_hdr_set_min_exec_ver@plt>
  4082e3:	mov    (%rbx),%rcx
  4082e6:	mov    $0x25,%esi
  4082eb:	lea    0x67(%rcx),%r8
  4082ef:	movb   $0x0,0x66(%rcx)
  4082f3:	test   $0x1,%r8b
  4082f7:	jne    4086b0 <rlog_degrade+0x4e0>
  4082fd:	test   $0x2,%r8b
  408301:	jne    4086e0 <rlog_degrade+0x510>
  408307:	test   $0x4,%r8b
  40830b:	jne    4086f8 <rlog_degrade+0x528>
  408311:	mov    %esi,%ecx
  408313:	xor    %eax,%eax
  408315:	mov    %r8,%rdi
  408318:	shr    $0x3,%ecx
  40831b:	test   $0x4,%sil
  40831f:	rep stos %rax,%es:(%rdi)
  408322:	jne    408590 <rlog_degrade+0x3c0>
  408328:	test   $0x2,%sil
  40832c:	jne    408570 <rlog_degrade+0x3a0>
  408332:	and    $0x1,%esi
  408335:	jne    408560 <rlog_degrade+0x390>
  40833b:	mov    (%rbx),%r11
  40833e:	mov    $0x110,%r13d
  408344:	lea    0x91(%r11),%rdx
  40834b:	movb   $0x0,0x90(%r11)
  408353:	test   $0x1,%dl
  408356:	jne    4086c0 <rlog_degrade+0x4f0>
  40835c:	test   $0x2,%dl
  40835f:	jne    4085e0 <rlog_degrade+0x410>
  408365:	test   $0x4,%dl
  408368:	jne    4085f8 <rlog_degrade+0x428>
  40836e:	mov    %r13d,%ecx
  408371:	xor    %eax,%eax
  408373:	mov    %rdx,%rdi
  408376:	shr    $0x3,%ecx
  408379:	test   $0x4,%r13b
  40837d:	rep stos %rax,%es:(%rdi)
  408380:	jne    408540 <rlog_degrade+0x370>
  408386:	test   $0x2,%r13b
  40838a:	jne    408520 <rlog_degrade+0x350>
  408390:	and    $0x1,%r13d
  408394:	jne    408510 <rlog_degrade+0x340>
  40839a:	mov    (%rbx),%r9
  40839d:	mov    $0x80,%r10d
  4083a3:	lea    0x1a1(%r9),%r11
  4083aa:	test   $0x1,%r11b
  4083ae:	jne    408610 <rlog_degrade+0x440>
  4083b4:	test   $0x2,%r11b
  4083b8:	jne    408650 <rlog_degrade+0x480>
  4083be:	test   $0x4,%r11b
  4083c2:	jne    408668 <rlog_degrade+0x498>
  4083c8:	mov    %r10d,%ecx
  4083cb:	xor    %eax,%eax
  4083cd:	mov    %r11,%rdi
  4083d0:	shr    $0x3,%ecx
  4083d3:	test   $0x4,%r10b
  4083d7:	rep stos %rax,%es:(%rdi)
  4083da:	jne    4084f0 <rlog_degrade+0x320>
  4083e0:	test   $0x2,%r10b
  4083e4:	jne    4084d0 <rlog_degrade+0x300>
  4083ea:	and    $0x1,%r10d
  4083ee:	jne    4084c8 <rlog_degrade+0x2f8>
  4083f4:	mov    (%rbx),%r8
  4083f7:	mov    $0x7eb,%esi
  4083fc:	lea    0x815(%r8),%r9
  408403:	movl   $0x0,0x808(%r8)
  40840e:	test   $0x1,%r9b
  408412:	jne    408630 <rlog_degrade+0x460>
  408418:	test   $0x2,%r9b
  40841c:	jne    408680 <rlog_degrade+0x4b0>
  408422:	test   $0x4,%r9b
  408426:	jne    408698 <rlog_degrade+0x4c8>
  40842c:	mov    %esi,%ecx
  40842e:	xor    %eax,%eax
  408430:	mov    %r9,%rdi
  408433:	shr    $0x3,%ecx
  408436:	test   $0x4,%sil
  40843a:	rep stos %rax,%es:(%rdi)
  40843d:	jne    4084b0 <rlog_degrade+0x2e0>
  40843f:	test   $0x2,%sil
  408443:	jne    408498 <rlog_degrade+0x2c8>
  408445:	and    $0x1,%esi
  408448:	jne    408490 <rlog_degrade+0x2c0>
  40844a:	mov    (%rbx),%rdx
  40844d:	mov    0x0(%rbp),%edi
  408450:	xor    %esi,%esi
  408452:	mov    $0x1000,%ecx
  408457:	callq  404ee0 <os_file_write_by_offset@plt>
  40845c:	test   %eax,%eax
  40845e:	je     4087a0 <rlog_degrade+0x5d0>
  408464:	mov    0x0(%rbp),%edi
  408467:	callq  405120 <os_file_close@plt>
  40846c:	lea    0x7c31(%rip),%rdi        # 4100a4 <__dso_handle+0x4dc>
  408473:	mov    %r12,%rsi
  408476:	xor    %eax,%eax
  408478:	callq  405180 <aq_printf_inner@plt>
  40847d:	add    $0x18,%rsp
  408481:	xor    %eax,%eax
  408483:	pop    %rbx
  408484:	pop    %rbp
  408485:	pop    %r12
  408487:	pop    %r13
  408489:	retq   
  40848a:	nopw   0x0(%rax,%rax,1)
  408490:	movb   $0x0,(%rdi)
  408493:	jmp    40844a <rlog_degrade+0x27a>
  408495:	nopl   (%rax)
  408498:	xor    %r11d,%r11d
  40849b:	add    $0x2,%rdi
  40849f:	mov    %r11w,-0x2(%rdi)
  4084a4:	and    $0x1,%esi
  4084a7:	je     40844a <rlog_degrade+0x27a>
  4084a9:	jmp    408490 <rlog_degrade+0x2c0>
  4084ab:	nopl   0x0(%rax,%rax,1)
  4084b0:	movl   $0x0,(%rdi)
  4084b6:	add    $0x4,%rdi
  4084ba:	test   $0x2,%sil
  4084be:	je     408445 <rlog_degrade+0x275>
  4084c0:	jmp    408498 <rlog_degrade+0x2c8>
  4084c2:	nopw   0x0(%rax,%rax,1)
  4084c8:	movb   $0x0,(%rdi)
  4084cb:	jmpq   4083f4 <rlog_degrade+0x224>
  4084d0:	xor    %edx,%edx
  4084d2:	add    $0x2,%rdi
  4084d6:	mov    %dx,-0x2(%rdi)
  4084da:	and    $0x1,%r10d
  4084de:	je     4083f4 <rlog_degrade+0x224>
  4084e4:	jmp    4084c8 <rlog_degrade+0x2f8>
  4084e6:	nopw   %cs:0x0(%rax,%rax,1)
  4084f0:	movl   $0x0,(%rdi)
  4084f6:	add    $0x4,%rdi
  4084fa:	test   $0x2,%r10b
  4084fe:	je     4083ea <rlog_degrade+0x21a>
  408504:	jmp    4084d0 <rlog_degrade+0x300>
  408506:	nopw   %cs:0x0(%rax,%rax,1)
  408510:	movb   $0x0,(%rdi)
  408513:	jmpq   40839a <rlog_degrade+0x1ca>
  408518:	nopl   0x0(%rax,%rax,1)
  408520:	xor    %r8d,%r8d
  408523:	add    $0x2,%rdi
  408527:	mov    %r8w,-0x2(%rdi)
  40852c:	and    $0x1,%r13d
  408530:	je     40839a <rlog_degrade+0x1ca>
  408536:	jmp    408510 <rlog_degrade+0x340>
  408538:	nopl   0x0(%rax,%rax,1)
  408540:	movl   $0x0,(%rdi)
  408546:	add    $0x4,%rdi
  40854a:	test   $0x2,%r13b
  40854e:	je     408390 <rlog_degrade+0x1c0>
  408554:	jmp    408520 <rlog_degrade+0x350>
  408556:	nopw   %cs:0x0(%rax,%rax,1)
  408560:	movb   $0x0,(%rdi)
  408563:	jmpq   40833b <rlog_degrade+0x16b>
  408568:	nopl   0x0(%rax,%rax,1)
  408570:	xor    %r10d,%r10d
  408573:	add    $0x2,%rdi
  408577:	mov    %r10w,-0x2(%rdi)
  40857c:	and    $0x1,%esi
  40857f:	je     40833b <rlog_degrade+0x16b>
  408585:	jmp    408560 <rlog_degrade+0x390>
  408587:	nopw   0x0(%rax,%rax,1)
  408590:	movl   $0x0,(%rdi)
  408596:	add    $0x4,%rdi
  40859a:	test   $0x2,%sil
  40859e:	je     408332 <rlog_degrade+0x162>
  4085a4:	jmp    408570 <rlog_degrade+0x3a0>
  4085a6:	nopw   %cs:0x0(%rax,%rax,1)
  4085b0:	lea    0x7ab4(%rip),%rdi        # 41006b <__dso_handle+0x4a3>
  4085b7:	mov    %r12,%rsi
  4085ba:	xor    %eax,%eax
  4085bc:	callq  405180 <aq_printf_inner@plt>
  4085c1:	xor    %eax,%eax
  4085c3:	callq  406590 <db_mdf_exit>
  4085c8:	add    $0x18,%rsp
  4085cc:	mov    $0xffffffff,%eax
  4085d1:	pop    %rbx
  4085d2:	pop    %rbp
  4085d3:	pop    %r12
  4085d5:	pop    %r13
  4085d7:	retq   
  4085d8:	nopl   0x0(%rax,%rax,1)
  4085e0:	xor    %esi,%esi
  4085e2:	add    $0x2,%rdx
  4085e6:	sub    $0x2,%r13d
  4085ea:	mov    %si,-0x2(%rdx)
  4085ee:	jmpq   408365 <rlog_degrade+0x195>
  4085f3:	nopl   0x0(%rax,%rax,1)
  4085f8:	movl   $0x0,(%rdx)
  4085fe:	sub    $0x4,%r13d
  408602:	add    $0x4,%rdx
  408606:	jmpq   40836e <rlog_degrade+0x19e>
  40860b:	nopl   0x0(%rax,%rax,1)
  408610:	movb   $0x0,0x1a1(%r9)
  408618:	lea    0x1a2(%r9),%r11
  40861f:	mov    $0x7f,%r10b
  408622:	jmpq   4083b4 <rlog_degrade+0x1e4>
  408627:	nopw   0x0(%rax,%rax,1)
  408630:	movb   $0x0,0x815(%r8)
  408638:	lea    0x816(%r8),%r9
  40863f:	mov    $0xea,%sil
  408642:	jmpq   408418 <rlog_degrade+0x248>
  408647:	nopw   0x0(%rax,%rax,1)
  408650:	xor    %r13d,%r13d
  408653:	add    $0x2,%r11
  408657:	sub    $0x2,%r10d
  40865b:	mov    %r13w,-0x2(%r11)
  408660:	jmpq   4083be <rlog_degrade+0x1ee>
  408665:	nopl   (%rax)
  408668:	movl   $0x0,(%r11)
  40866f:	sub    $0x4,%r10d
  408673:	add    $0x4,%r11
  408677:	jmpq   4083c8 <rlog_degrade+0x1f8>
  40867c:	nopl   0x0(%rax)
  408680:	xor    %r10d,%r10d
  408683:	add    $0x2,%r9
  408687:	sub    $0x2,%esi
  40868a:	mov    %r10w,-0x2(%r9)
  40868f:	jmpq   408422 <rlog_degrade+0x252>
  408694:	nopl   0x0(%rax)
  408698:	movl   $0x0,(%r9)
  40869f:	sub    $0x4,%esi
  4086a2:	add    $0x4,%r9
  4086a6:	jmpq   40842c <rlog_degrade+0x25c>
  4086ab:	nopl   0x0(%rax,%rax,1)
  4086b0:	movb   $0x0,0x67(%rcx)
  4086b4:	lea    0x68(%rcx),%r8
  4086b8:	mov    $0x24,%sil
  4086bb:	jmpq   4082fd <rlog_degrade+0x12d>
  4086c0:	movb   $0x0,0x91(%r11)
  4086c8:	lea    0x92(%r11),%rdx
  4086cf:	mov    $0xf,%r13b
  4086d2:	jmpq   40835c <rlog_degrade+0x18c>
  4086d7:	nopw   0x0(%rax,%rax,1)
  4086e0:	xor    %r9d,%r9d
  4086e3:	add    $0x2,%r8
  4086e7:	sub    $0x2,%esi
  4086ea:	mov    %r9w,-0x2(%r8)
  4086ef:	jmpq   408307 <rlog_degrade+0x137>
  4086f4:	nopl   0x0(%rax)
  4086f8:	movl   $0x0,(%r8)
  4086ff:	sub    $0x4,%esi
  408702:	add    $0x4,%r8
  408706:	jmpq   408311 <rlog_degrade+0x141>
  40870b:	nopl   0x0(%rax,%rax,1)
  408710:	lea    0x7866(%rip),%rdi        # 40ff7d <__dso_handle+0x3b5>
  408717:	mov    %r12,%rsi
  40871a:	callq  405180 <aq_printf_inner@plt>
  40871f:	xor    %eax,%eax
  408721:	callq  406590 <db_mdf_exit>
  408726:	jmpq   4085c8 <rlog_degrade+0x3f8>
  40872b:	nopl   0x0(%rax,%rax,1)
  408730:	lea    0x7872(%rip),%rdi        # 40ffa9 <__dso_handle+0x3e1>
  408737:	mov    %r12,%rsi
  40873a:	callq  405180 <aq_printf_inner@plt>
  40873f:	xor    %eax,%eax
  408741:	callq  406590 <db_mdf_exit>
  408746:	jmpq   4085c8 <rlog_degrade+0x3f8>
  40874b:	nopl   0x0(%rax,%rax,1)
  408750:	test   %r13w,%r13w
  408754:	jne    408284 <rlog_degrade+0xb4>
  40875a:	lea    0x8107(%rip),%rdi        # 410868 <__dso_handle+0xca0>
  408761:	mov    %r12,%rsi
  408764:	xor    %eax,%eax
  408766:	callq  405180 <aq_printf_inner@plt>
  40876b:	xor    %eax,%eax
  40876d:	callq  406590 <db_mdf_exit>
  408772:	jmpq   4085c8 <rlog_degrade+0x3f8>
  408777:	nopw   0x0(%rax,%rax,1)
  408780:	lea    0x8189(%rip),%rdi        # 410910 <__dso_handle+0xd48>
  408787:	mov    %r12,%rsi
  40878a:	xor    %eax,%eax
  40878c:	callq  405180 <aq_printf_inner@plt>
  408791:	xor    %eax,%eax
  408793:	callq  406590 <db_mdf_exit>
  408798:	jmpq   4085c8 <rlog_degrade+0x3f8>
  40879d:	nopl   (%rax)
  4087a0:	lea    0x78e4(%rip),%rdi        # 41008b <__dso_handle+0x4c3>
  4087a7:	mov    %r12,%rsi
  4087aa:	callq  405180 <aq_printf_inner@plt>
  4087af:	xor    %eax,%eax
  4087b1:	callq  406590 <db_mdf_exit>
  4087b6:	jmpq   4085c8 <rlog_degrade+0x3f8>
  4087bb:	nopl   0x0(%rax,%rax,1)
  4087c0:	lea    0x77cd(%rip),%rdi        # 40ff94 <__dso_handle+0x3cc>
  4087c7:	mov    %r12,%rsi
  4087ca:	xor    %eax,%eax
  4087cc:	callq  405180 <aq_printf_inner@plt>
  4087d1:	xor    %eax,%eax
  4087d3:	callq  406590 <db_mdf_exit>
  4087d8:	jmpq   4085c8 <rlog_degrade+0x3f8>
  4087dd:	nopl   (%rax)

00000000004087e0 <mdf_check_dsc_all_ep_is_ok>:
  4087e0:	lea    0x225a79(%rip),%rax        # 62e260 <g_dmmdf_para>
  4087e7:	cmpb   $0x0,0x21d(%rax)
  4087ee:	jne    408800 <mdf_check_dsc_all_ep_is_ok+0x20>
  4087f0:	mov    $0x1,%eax
  4087f5:	retq   
  4087f6:	nopw   %cs:0x0(%rax,%rax,1)
  408800:	push   %rbx
  408801:	xor    %eax,%eax
  408803:	sub    $0x100,%rsp
  40880a:	callq  4051f0 <dmdcr_cfg_sys_get@plt>
  40880f:	movzbl 0x344(%rax),%ebx
  408816:	mov    $0x4,%edi
  40881b:	mov    %ebx,%esi
  40881d:	callq  4052c0 <dcr3_dll_find_group_seqno@plt>
  408822:	cmp    $0xffff,%ax
  408826:	mov    %ebx,%edx
  408828:	lea    0x788f(%rip),%rsi        # 4100be <__dso_handle+0x4f6>
  40882f:	je     4088c0 <mdf_check_dsc_all_ep_is_ok+0xe0>
  408835:	movzwl %ax,%ebx
  408838:	lea    0x30(%rsp),%rsi
  40883d:	mov    %ebx,%edi
  40883f:	callq  405050 <dcr3_dll_get_grp_info@plt>
  408844:	test   %eax,%eax
  408846:	mov    %eax,%edx
  408848:	lea    0x80f9(%rip),%rsi        # 410948 <__dso_handle+0xd80>
  40884f:	js     4088c0 <mdf_check_dsc_all_ep_is_ok+0xe0>
  408851:	lea    0x20(%rsp),%rcx
  408856:	lea    0x10(%rsp),%rdx
  40885b:	lea    0xf(%rsp),%rsi
  408860:	mov    %ebx,%edi
  408862:	callq  404d60 <dcr3_dll_group_get_ok_ep_arr@plt>
  408867:	test   %eax,%eax
  408869:	js     4088b0 <mdf_check_dsc_all_ep_is_ok+0xd0>
  40886b:	movzbl 0xf(%rsp),%edx
  408870:	cmp    %dl,0xb6(%rsp)
  408877:	je     4088a0 <mdf_check_dsc_all_ep_is_ok+0xc0>
  408879:	mov    0x222720(%rip),%rcx        # 62afa0 <stderr@GLIBC_2.2.5>
  408880:	lea    0x8111(%rip),%rsi        # 410998 <__dso_handle+0xdd0>
  408887:	xor    %eax,%eax
  408889:	mov    (%rcx),%rdi
  40888c:	callq  405000 <aq_fprintf_inner@plt>
  408891:	xor    %eax,%eax
  408893:	add    $0x100,%rsp
  40889a:	pop    %rbx
  40889b:	retq   
  40889c:	nopl   0x0(%rax)
  4088a0:	mov    $0x1,%eax
  4088a5:	jmp    408893 <mdf_check_dsc_all_ep_is_ok+0xb3>
  4088a7:	nopw   0x0(%rax,%rax,1)
  4088b0:	lea    0x80b9(%rip),%rsi        # 410970 <__dso_handle+0xda8>
  4088b7:	mov    %eax,%edx
  4088b9:	nopl   0x0(%rax)
  4088c0:	mov    0x2226d9(%rip),%rdi        # 62afa0 <stderr@GLIBC_2.2.5>
  4088c7:	xor    %eax,%eax
  4088c9:	mov    (%rdi),%rdi
  4088cc:	callq  405000 <aq_fprintf_inner@plt>
  4088d1:	add    $0x100,%rsp
  4088d8:	xor    %eax,%eax
  4088da:	pop    %rbx
  4088db:	retq   
  4088dc:	nopl   0x0(%rax)

00000000004088e0 <mdf_degrade_rlog_pkg>:
  4088e0:	push   %r14
  4088e2:	mov    %rdi,%r14
  4088e5:	lea    0x80ec(%rip),%rdi        # 4109d8 <__dso_handle+0xe10>
  4088ec:	push   %r13
  4088ee:	push   %r12
  4088f0:	push   %rbp
  4088f1:	mov    $0xffffffff,%ebp
  4088f6:	push   %rbx
  4088f7:	sub    $0x120,%rsp
  4088fe:	callq  4050b0 <utl_version_to_number@plt>
  408903:	xor    %eax,%eax
  408905:	callq  4087e0 <mdf_check_dsc_all_ep_is_ok>
  40890a:	test   %eax,%eax
  40890c:	je     408a12 <mdf_degrade_rlog_pkg+0x132>
  408912:	xor    %eax,%eax
  408914:	callq  4050d0 <mpp_cfg_sys_mutex_create@plt>
  408919:	lea    0x225e80(%rip),%rsi        # 62e7a0 <fil_path>
  408920:	mov    %r14,%rdi
  408923:	callq  4052d0 <ini_read_info_low@plt>
  408928:	mov    %eax,%ebx
  40892a:	xor    %eax,%eax
  40892c:	test   %ebx,%ebx
  40892e:	js     408ae3 <mdf_degrade_rlog_pkg+0x203>
  408934:	lea    0x10(%rsp),%r13
  408939:	callq  404f30 <ini_info_get@plt>
  40893e:	lea    0x1e0(%rax),%rsi
  408945:	mov    $0x100,%edx
  40894a:	mov    %r13,%rdi
  40894d:	mov    %rax,%rbp
  408950:	callq  404eb0 <strncpy@plt>
  408955:	xor    %eax,%eax
  408957:	movb   $0x0,0x110(%rsp)
  40895f:	callq  404f80 <mpp_cfg_sys_mutex_free@plt>
  408964:	xor    %eax,%eax
  408966:	callq  404e70 <ini_enter@plt>
  40896b:	mov    %rbp,%rdi
  40896e:	callq  404ed0 <ini_clear_trash@plt>
  408973:	xor    %eax,%eax
  408975:	callq  404d70 <ini_leave@plt>
  40897a:	callq  405360 <ini_mutex_free@plt>
  40897f:	xor    %eax,%eax
  408981:	callq  405510 <ctl_sys_init@plt>
  408986:	xor    %esi,%esi
  408988:	mov    %r13,%rdi
  40898b:	callq  4053f0 <ctl_sys_add_file@plt>
  408990:	lea    0x8(%rsp),%rsi
  408995:	xor    %edx,%edx
  408997:	mov    %r13,%rdi
  40899a:	callq  404f00 <ctl_read_from_file@plt>
  40899f:	test   %eax,%eax
  4089a1:	mov    %eax,%ebp
  4089a3:	js     408a28 <mdf_degrade_rlog_pkg+0x148>
  4089a9:	mov    0x8(%rsp),%rax
  4089ae:	mov    0xc8(%rax),%r12
  4089b5:	test   %r12,%r12
  4089b8:	jne    4089d1 <mdf_degrade_rlog_pkg+0xf1>
  4089ba:	jmpq   408ade <mdf_degrade_rlog_pkg+0x1fe>
  4089bf:	nop
  4089c0:	mov    0x288(%r12),%r12
  4089c8:	test   %r12,%r12
  4089cb:	je     408a70 <mdf_degrade_rlog_pkg+0x190>
  4089d1:	cmpw   $0x2,(%r12)
  4089d7:	jne    4089c0 <mdf_degrade_rlog_pkg+0xe0>
  4089d9:	mov    0x258(%r12),%rbx
  4089e1:	test   %rbx,%rbx
  4089e4:	jne    4089fc <mdf_degrade_rlog_pkg+0x11c>
  4089e6:	jmp    4089c0 <mdf_degrade_rlog_pkg+0xe0>
  4089e8:	nopl   0x0(%rax,%rax,1)
  4089f0:	mov    0x248(%rbx),%rbx
  4089f7:	test   %rbx,%rbx
  4089fa:	je     4089c0 <mdf_degrade_rlog_pkg+0xe0>
  4089fc:	lea    0x4(%rbx),%rdi
  408a00:	callq  4081d0 <rlog_degrade>
  408a05:	test   %eax,%eax
  408a07:	mov    %eax,%ebp
  408a09:	jns    4089f0 <mdf_degrade_rlog_pkg+0x110>
  408a0b:	xor    %eax,%eax
  408a0d:	callq  404db0 <ctl_sys_destory@plt>
  408a12:	add    $0x120,%rsp
  408a19:	mov    %ebp,%eax
  408a1b:	pop    %rbx
  408a1c:	pop    %rbp
  408a1d:	pop    %r12
  408a1f:	pop    %r13
  408a21:	pop    %r14
  408a23:	retq   
  408a24:	nopl   0x0(%rax)
  408a28:	cmp    $0xfffff771,%eax
  408a2d:	mov    %r13,%rdx
  408a30:	je     408a4c <mdf_degrade_rlog_pkg+0x16c>
  408a32:	mov    0x222567(%rip),%rdi        # 62afa0 <stderr@GLIBC_2.2.5>
  408a39:	lea    0x7ff0(%rip),%rsi        # 410a30 <__dso_handle+0xe68>
  408a40:	xor    %eax,%eax
  408a42:	mov    (%rdi),%rdi
  408a45:	callq  405000 <aq_fprintf_inner@plt>
  408a4a:	jmp    408a0b <mdf_degrade_rlog_pkg+0x12b>
  408a4c:	mov    0x22254d(%rip),%r8        # 62afa0 <stderr@GLIBC_2.2.5>
  408a53:	lea    0x7679(%rip),%rsi        # 4100d3 <__dso_handle+0x50b>
  408a5a:	xor    %eax,%eax
  408a5c:	mov    (%r8),%rdi
  408a5f:	callq  405000 <aq_fprintf_inner@plt>
  408a64:	jmp    408a0b <mdf_degrade_rlog_pkg+0x12b>
  408a66:	nopw   %cs:0x0(%rax,%rax,1)
  408a70:	mov    0x8(%rsp),%rsi
  408a75:	cmpl   $0x1,0xd8(%rsi)
  408a7c:	je     408ab2 <mdf_degrade_rlog_pkg+0x1d2>
  408a7e:	mov    %r14,%rdi
  408a81:	callq  4053a0 <ctl_info_flush@plt>
  408a86:	test   %eax,%eax
  408a88:	mov    %eax,%ebp
  408a8a:	js     408abe <mdf_degrade_rlog_pkg+0x1de>
  408a8c:	mov    0x2223ad(%rip),%rdx        # 62ae40 <stdout@GLIBC_2.2.5>
  408a93:	lea    0x7fd6(%rip),%rsi        # 410a70 <__dso_handle+0xea8>
  408a9a:	xor    %eax,%eax
  408a9c:	xor    %ebp,%ebp
  408a9e:	mov    (%rdx),%rdi
  408aa1:	callq  405000 <aq_fprintf_inner@plt>
  408aa6:	xor    %eax,%eax
  408aa8:	callq  404db0 <ctl_sys_destory@plt>
  408aad:	jmpq   408a12 <mdf_degrade_rlog_pkg+0x132>
  408ab2:	movl   $0x0,0xd8(%rsi)
  408abc:	jmp    408a7e <mdf_degrade_rlog_pkg+0x19e>
  408abe:	mov    0x2224db(%rip),%rcx        # 62afa0 <stderr@GLIBC_2.2.5>
  408ac5:	lea    0x7625(%rip),%rsi        # 4100f1 <__dso_handle+0x529>
  408acc:	mov    %r13,%rdx
  408acf:	xor    %eax,%eax
  408ad1:	mov    (%rcx),%rdi
  408ad4:	callq  405000 <aq_fprintf_inner@plt>
  408ad9:	jmpq   408a0b <mdf_degrade_rlog_pkg+0x12b>
  408ade:	mov    %rax,%rsi
  408ae1:	jmp    408a75 <mdf_degrade_rlog_pkg+0x195>
  408ae3:	callq  404f80 <mpp_cfg_sys_mutex_free@plt>
  408ae8:	mov    0x2224b1(%rip),%r9        # 62afa0 <stderr@GLIBC_2.2.5>
  408aef:	lea    0x225caa(%rip),%rdx        # 62e7a0 <fil_path>
  408af6:	lea    0x7f0b(%rip),%rsi        # 410a08 <__dso_handle+0xe40>
  408afd:	mov    %ebx,%ecx
  408aff:	xor    %eax,%eax
  408b01:	mov    $0x98,%bpl
  408b04:	mov    (%r9),%rdi
  408b07:	callq  405000 <aq_fprintf_inner@plt>
  408b0c:	jmpq   408a12 <mdf_degrade_rlog_pkg+0x132>
  408b11:	nopl   0x0(%rax,%rax,1)
  408b16:	nopw   %cs:0x0(%rax,%rax,1)

0000000000408b20 <bmeta_process>:
  408b20:	push   %r15
  408b22:	push   %r14
  408b24:	push   %r13
  408b26:	push   %r12
  408b28:	push   %rbp
  408b29:	push   %rbx
  408b2a:	sub    $0x28,%rsp
  408b2e:	lea    0x225e4b(%rip),%rax        # 62e980 <bufx>
  408b35:	lea    0x225c64(%rip),%rbp        # 62e7a0 <fil_path>
  408b3c:	lea    0x223d45(%rip),%rbx        # 62c888 <buf>
  408b43:	mov    %rdi,0x8(%rsp)
  408b48:	add    $0x1ff,%rax
  408b4e:	mov    %rbp,%rdi
  408b51:	and    $0xfffffffffffffe00,%rax
  408b57:	mov    %rax,(%rbx)
  408b5a:	callq  405540 <.plt.got>
  408b5f:	test   %eax,%eax
  408b61:	je     4099b2 <bmeta_process+0xe92>
  408b67:	mov    %rbp,%rdi
  408b6a:	callq  404ef0 <os_file_open_normal@plt>
  408b6f:	lea    0x2228ce(%rip),%rdx        # 62b444 <file>
  408b76:	cmp    $0xffffffff,%eax
  408b79:	mov    %eax,%edi
  408b7b:	mov    %eax,(%rdx)
  408b7d:	je     4099fa <bmeta_process+0xeda>
  408b83:	lea    0x223cfe(%rip),%rsi        # 62c888 <buf>
  408b8a:	mov    $0x1,%ebx
  408b8f:	mov    $0x2000,%r13d
  408b95:	xor    %r12d,%r12d
  408b98:	mov    0x8(%rsp),%r14
  408b9d:	mov    (%rsi),%rdx
  408ba0:	jmp    408bdf <bmeta_process+0xbf>
  408ba2:	nopw   0x0(%rax,%rax,1)
  408ba8:	lea    0x223cd9(%rip),%rdi        # 62c888 <buf>
  408baf:	mov    (%rdi),%rdx
  408bb2:	mov    0xa8(%rdx),%r13d
  408bb9:	cmp    $0x2000,%r13d
  408bc0:	jbe    409960 <bmeta_process+0xe40>
  408bc6:	cmp    $0xfffff,%r13d
  408bcd:	ja     408c08 <bmeta_process+0xe8>
  408bcf:	test   %ebx,%ebx
  408bd1:	je     408c4c <bmeta_process+0x12c>
  408bd3:	lea    0x22286a(%rip),%r10        # 62b444 <file>
  408bda:	xor    %ebx,%ebx
  408bdc:	mov    (%r10),%edi
  408bdf:	xor    %esi,%esi
  408be1:	mov    %r13d,%ecx
  408be4:	callq  405350 <os_file_read_by_offset@plt>
  408be9:	test   %eax,%eax
  408beb:	jne    408ba8 <bmeta_process+0x88>
  408bed:	lea    0x73b5(%rip),%rdi        # 40ffa9 <__dso_handle+0x3e1>
  408bf4:	mov    %rbp,%rsi
  408bf7:	callq  405180 <aq_printf_inner@plt>
  408bfc:	xor    %eax,%eax
  408bfe:	callq  406590 <db_mdf_exit>
  408c03:	jmp    408ba8 <bmeta_process+0x88>
  408c05:	nopl   (%rax)
  408c08:	lea    0x200(%r13),%esi
  408c0f:	lea    0x7e8a(%rip),%rdx        # 410aa0 <__dso_handle+0xed8>
  408c16:	mov    $0x3d5,%ecx
  408c1b:	mov    %r14,%rdi
  408c1e:	callq  404d90 <mem_malloc_ex@plt>
  408c23:	test   %rax,%rax
  408c26:	mov    %rax,%r12
  408c29:	je     4099cd <bmeta_process+0xead>
  408c2f:	lea    0x1ff(%r12),%rdx
  408c37:	lea    0x223c4a(%rip),%r8        # 62c888 <buf>
  408c3e:	and    $0xfffffffffffffe00,%rdx
  408c45:	test   %ebx,%ebx
  408c47:	mov    %rdx,(%r8)
  408c4a:	jne    408bd3 <bmeta_process+0xb3>
  408c4c:	cmpw   $0xe,0x120(%rdx)
  408c54:	mov    %r12,0x18(%rsp)
  408c59:	je     408c70 <bmeta_process+0x150>
  408c5b:	lea    0x7e76(%rip),%rdi        # 410ad8 <__dso_handle+0xf10>
  408c62:	xor    %eax,%eax
  408c64:	callq  405180 <aq_printf_inner@plt>
  408c69:	xor    %eax,%eax
  408c6b:	callq  406590 <db_mdf_exit>
  408c70:	xor    %eax,%eax
  408c72:	callq  407260 <show_bmeta_info>
  408c77:	lea    0x223c0a(%rip),%r10        # 62c888 <buf>
  408c7e:	mov    (%r10),%r15
  408c81:	cmpw   $0xe,0x120(%r15)
  408c8a:	je     408cab <bmeta_process+0x18b>
  408c8c:	lea    0x7e45(%rip),%rdi        # 410ad8 <__dso_handle+0xf10>
  408c93:	xor    %eax,%eax
  408c95:	callq  405180 <aq_printf_inner@plt>
  408c9a:	xor    %eax,%eax
  408c9c:	callq  406590 <db_mdf_exit>
  408ca1:	lea    0x223be0(%rip),%r11        # 62c888 <buf>
  408ca8:	mov    (%r11),%r15
  408cab:	mov    0xff8(%r15),%eax
  408cb2:	lea    0x7e4f(%rip),%rdi        # 410b08 <__dso_handle+0xf40>
  408cb9:	mov    %eax,0x14(%rsp)
  408cbd:	xor    %eax,%eax
  408cbf:	callq  405180 <aq_printf_inner@plt>
  408cc4:	lea    0x7a85(%rip),%rdi        # 410750 <__dso_handle+0xb88>
  408ccb:	xor    %eax,%eax
  408ccd:	callq  405180 <aq_printf_inner@plt>
  408cd2:	mov    0x22226f(%rip),%r12        # 62af48 <stdin@GLIBC_2.2.5>
  408cd9:	mov    (%r12),%rdi
  408cdd:	callq  405160 <fflush@plt>
  408ce2:	lea    0x2258d7(%rip),%rbx        # 62e5c0 <org_input>
  408ce9:	mov    (%r12),%rdx
  408ced:	mov    $0x3,%esi
  408cf2:	mov    %rbx,%rdi
  408cf5:	mov    %rbx,%r14
  408cf8:	callq  405320 <fgets@plt>
  408cfd:	cmpb   $0x20,(%rbx)
  408d00:	jne    408d12 <bmeta_process+0x1f2>
  408d02:	nopw   0x0(%rax,%rax,1)
  408d08:	add    $0x1,%r14
  408d0c:	cmpb   $0x20,(%r14)
  408d10:	je     408d08 <bmeta_process+0x1e8>
  408d12:	mov    %r14,%rdi
  408d15:	callq  404e50 <strlen@plt>
  408d1a:	test   %eax,%eax
  408d1c:	je     408d3c <bmeta_process+0x21c>
  408d1e:	mov    %eax,%ebp
  408d20:	lea    -0x1(%r14,%rbp,1),%rdx
  408d25:	cmpb   $0x20,(%rdx)
  408d28:	jne    408d3c <bmeta_process+0x21c>
  408d2a:	nopw   0x0(%rax,%rax,1)
  408d30:	movb   $0x0,(%rdx)
  408d33:	sub    $0x1,%rdx
  408d37:	cmpb   $0x20,(%rdx)
  408d3a:	je     408d30 <bmeta_process+0x210>
  408d3c:	lea    0x223b3d(%rip),%rbp        # 62c880 <input>
  408d43:	xor    %esi,%esi
  408d45:	mov    %r14,%rdi
  408d48:	mov    $0xa,%edx
  408d4d:	mov    %r14,0x0(%rbp)
  408d51:	callq  405260 <strtol@plt>
  408d56:	lea    0x325e6f(%rip),%r14        # 72ebcc <value>
  408d5d:	cmp    $0x2,%ax
  408d61:	mov    %ax,(%r14)
  408d65:	je     408e10 <bmeta_process+0x2f0>
  408d6b:	nopl   0x0(%rax,%rax,1)
  408d70:	mov    0x0(%rbp),%rcx
  408d74:	movzbl (%rcx),%esi
  408d77:	and    $0xffffffdf,%esi
  408d7a:	cmp    $0x51,%sil
  408d7e:	je     4099a3 <bmeta_process+0xe83>
  408d84:	lea    0x7233(%rip),%rdi        # 40ffbe <__dso_handle+0x3f6>
  408d8b:	xor    %eax,%eax
  408d8d:	mov    %rbx,%r15
  408d90:	callq  405180 <aq_printf_inner@plt>
  408d95:	mov    (%r12),%rdi
  408d99:	callq  405160 <fflush@plt>
  408d9e:	mov    (%r12),%rdx
  408da2:	mov    $0x3,%esi
  408da7:	mov    %rbx,%rdi
  408daa:	callq  405320 <fgets@plt>
  408daf:	cmpb   $0x20,(%rbx)
  408db2:	jne    408dc2 <bmeta_process+0x2a2>
  408db4:	nopl   0x0(%rax)
  408db8:	add    $0x1,%r15
  408dbc:	cmpb   $0x20,(%r15)
  408dc0:	je     408db8 <bmeta_process+0x298>
  408dc2:	mov    %r15,%rdi
  408dc5:	callq  404e50 <strlen@plt>
  408dca:	test   %eax,%eax
  408dcc:	je     408dee <bmeta_process+0x2ce>
  408dce:	mov    %eax,%edi
  408dd0:	lea    -0x1(%r15,%rdi,1),%r8
  408dd5:	cmpb   $0x20,(%r8)
  408dd9:	jne    408dee <bmeta_process+0x2ce>
  408ddb:	nopl   0x0(%rax,%rax,1)
  408de0:	movb   $0x0,(%r8)
  408de4:	sub    $0x1,%r8
  408de8:	cmpb   $0x20,(%r8)
  408dec:	je     408de0 <bmeta_process+0x2c0>
  408dee:	xor    %esi,%esi
  408df0:	mov    $0xa,%edx
  408df5:	mov    %r15,%rdi
  408df8:	mov    %r15,0x0(%rbp)
  408dfc:	callq  405260 <strtol@plt>
  408e01:	cmp    $0x2,%ax
  408e05:	mov    %ax,(%r14)
  408e09:	jne    408d70 <bmeta_process+0x250>
  408e0f:	nop
  408e10:	lea    0x71c2(%rip),%rdi        # 40ffd9 <__dso_handle+0x411>
  408e17:	xor    %eax,%eax
  408e19:	mov    %rbx,%r15
  408e1c:	callq  405180 <aq_printf_inner@plt>
  408e21:	mov    (%r12),%rdi
  408e25:	callq  405160 <fflush@plt>
  408e2a:	mov    (%r12),%rdx
  408e2e:	mov    $0x80,%esi
  408e33:	mov    %rbx,%rdi
  408e36:	callq  405320 <fgets@plt>
  408e3b:	cmpb   $0x20,(%rbx)
  408e3e:	jne    408e4a <bmeta_process+0x32a>
  408e40:	add    $0x1,%r15
  408e44:	cmpb   $0x20,(%r15)
  408e48:	je     408e40 <bmeta_process+0x320>
  408e4a:	mov    %r15,%rdi
  408e4d:	callq  404e50 <strlen@plt>
  408e52:	test   %eax,%eax
  408e54:	je     408e76 <bmeta_process+0x356>
  408e56:	mov    %eax,%r9d
  408e59:	lea    -0x1(%r15,%r9,1),%r10
  408e5e:	cmpb   $0x20,(%r10)
  408e62:	jne    408e76 <bmeta_process+0x356>
  408e64:	nopl   0x0(%rax)
  408e68:	movb   $0x0,(%r10)
  408e6c:	sub    $0x1,%r10
  408e70:	cmpb   $0x20,(%r10)
  408e74:	je     408e68 <bmeta_process+0x348>
  408e76:	mov    %r15,%rdi
  408e79:	mov    %r15,0x0(%rbp)
  408e7d:	callq  404e50 <strlen@plt>
  408e82:	xor    %edx,%edx
  408e84:	xor    %esi,%esi
  408e86:	mov    %r15,%rdi
  408e89:	movb   $0x0,-0x1(%r15,%rax,1)
  408e8f:	callq  404dd0 <strtoul@plt>
  408e94:	lea    0x2258e5(%rip),%r11        # 62e780 <value32>
  408e9b:	mov    0x0(%rbp),%rdi
  408e9f:	mov    $0xa,%edx
  408ea4:	xor    %esi,%esi
  408ea6:	mov    %eax,(%r11)
  408ea9:	callq  404d30 <strtoll@plt>
  408eae:	cmpw   $0x2,(%r14)
  408eb3:	lea    0x225386(%rip),%rdx        # 62e240 <value64>
  408eba:	mov    %rax,(%rdx)
  408ebd:	jne    409025 <bmeta_process+0x505>
  408ec3:	mov    0x0(%rbp),%rax
  408ec7:	cmpb   $0x2d,(%rax)
  408eca:	je     409990 <bmeta_process+0xe70>
  408ed0:	lea    0x2258a9(%rip),%rcx        # 62e780 <value32>
  408ed7:	mov    (%rcx),%esi
  408ed9:	lea    -0x1(%rsi),%edi
  408edc:	cmp    $0xfffffffd,%edi
  408edf:	ja     409990 <bmeta_process+0xe70>
  408ee5:	lea    0x225a74(%rip),%r15        # 62e960 <bakfile_num>
  408eec:	lea    0x223995(%rip),%r14        # 62c888 <buf>
  408ef3:	mov    (%r15),%r9d
  408ef6:	mov    (%r14),%r8
  408ef9:	test   %r9d,%r9d
  408efc:	mov    %esi,0x8(%r8)
  408f00:	je     409025 <bmeta_process+0x505>
  408f06:	lea    0x325cd3(%rip),%r11        # 72ebe0 <db_magic>
  408f0d:	mov    0x14(%rsp),%r10d
  408f12:	lea    -0x1(%r9),%ecx
  408f16:	mov    $0x1,%eax
  408f1b:	and    $0x7,%ecx
  408f1e:	mov    (%r11),%edx
  408f21:	add    %r10,%r8
  408f24:	cmp    %r9d,%eax
  408f27:	mov    %edx,0x8(%r8)
  408f2b:	je     409025 <bmeta_process+0x505>
  408f31:	test   %ecx,%ecx
  408f33:	je     408fbe <bmeta_process+0x49e>
  408f39:	cmp    $0x1,%ecx
  408f3c:	je     408faa <bmeta_process+0x48a>
  408f3e:	cmp    $0x2,%ecx
  408f41:	je     408f9b <bmeta_process+0x47b>
  408f43:	cmp    $0x3,%ecx
  408f46:	je     408f8c <bmeta_process+0x46c>
  408f48:	cmp    $0x4,%ecx
  408f4b:	je     408f7d <bmeta_process+0x45d>
  408f4d:	cmp    $0x5,%ecx
  408f50:	je     408f70 <bmeta_process+0x450>
  408f52:	cmp    $0x6,%ecx
  408f55:	je     408f63 <bmeta_process+0x443>
  408f57:	mov    %edx,0x1008(%r8)
  408f5e:	mov    $0x2,%eax
  408f63:	mov    %eax,%esi
  408f65:	add    $0x1,%eax
  408f68:	shl    $0xc,%esi
  408f6b:	mov    %edx,0x8(%r8,%rsi,1)
  408f70:	mov    %eax,%edi
  408f72:	add    $0x1,%eax
  408f75:	shl    $0xc,%edi
  408f78:	mov    %edx,0x8(%r8,%rdi,1)
  408f7d:	mov    %eax,%r14d
  408f80:	add    $0x1,%eax
  408f83:	shl    $0xc,%r14d
  408f87:	mov    %edx,0x8(%r8,%r14,1)
  408f8c:	mov    %eax,%r15d
  408f8f:	add    $0x1,%eax
  408f92:	shl    $0xc,%r15d
  408f96:	mov    %edx,0x8(%r8,%r15,1)
  408f9b:	mov    %eax,%r10d
  408f9e:	add    $0x1,%eax
  408fa1:	shl    $0xc,%r10d
  408fa5:	mov    %edx,0x8(%r8,%r10,1)
  408faa:	mov    %eax,%r11d
  408fad:	add    $0x1,%eax
  408fb0:	shl    $0xc,%r11d
  408fb4:	cmp    %r9d,%eax
  408fb7:	mov    %edx,0x8(%r8,%r11,1)
  408fbc:	je     409025 <bmeta_process+0x505>
  408fbe:	mov    %eax,%ecx
  408fc0:	lea    0x1(%rax),%esi
  408fc3:	lea    0x2(%rax),%edi
  408fc6:	shl    $0xc,%ecx
  408fc9:	lea    0x3(%rax),%r14d
  408fcd:	lea    0x4(%rax),%r15d
  408fd1:	mov    %edx,0x8(%r8,%rcx,1)
  408fd6:	lea    0x5(%rax),%r10d
  408fda:	lea    0x6(%rax),%r11d
  408fde:	lea    0x7(%rax),%ecx
  408fe1:	add    $0x8,%eax
  408fe4:	shl    $0xc,%esi
  408fe7:	shl    $0xc,%edi
  408fea:	shl    $0xc,%r14d
  408fee:	shl    $0xc,%r15d
  408ff2:	shl    $0xc,%r10d
  408ff6:	shl    $0xc,%r11d
  408ffa:	shl    $0xc,%ecx
  408ffd:	cmp    %r9d,%eax
  409000:	mov    %edx,0x8(%r8,%rsi,1)
  409005:	mov    %edx,0x8(%r8,%rdi,1)
  40900a:	mov    %edx,0x8(%r8,%r14,1)
  40900f:	mov    %edx,0x8(%r8,%r15,1)
  409014:	mov    %edx,0x8(%r8,%r10,1)
  409019:	mov    %edx,0x8(%r8,%r11,1)
  40901e:	mov    %edx,0x8(%r8,%rcx,1)
  409023:	jne    408fbe <bmeta_process+0x49e>
  409025:	xor    %eax,%eax
  409027:	callq  407260 <show_bmeta_info>
  40902c:	lea    0x77fd(%rip),%rdi        # 410830 <__dso_handle+0xc68>
  409033:	xor    %eax,%eax
  409035:	callq  405180 <aq_printf_inner@plt>
  40903a:	mov    (%r12),%rdi
  40903e:	callq  405160 <fflush@plt>
  409043:	mov    (%r12),%rdx
  409047:	mov    $0x2,%esi
  40904c:	mov    %rbx,%rdi
  40904f:	callq  405320 <fgets@plt>
  409054:	cmpb   $0x20,(%rbx)
  409057:	jne    409069 <bmeta_process+0x549>
  409059:	nopl   0x0(%rax)
  409060:	add    $0x1,%rbx
  409064:	cmpb   $0x20,(%rbx)
  409067:	je     409060 <bmeta_process+0x540>
  409069:	mov    %rbx,%rdi
  40906c:	callq  404e50 <strlen@plt>
  409071:	test   %eax,%eax
  409073:	je     409096 <bmeta_process+0x576>
  409075:	mov    %eax,%r8d
  409078:	lea    -0x1(%rbx,%r8,1),%r9
  40907d:	cmpb   $0x20,(%r9)
  409081:	jne    409096 <bmeta_process+0x576>
  409083:	nopl   0x0(%rax,%rax,1)
  409088:	movb   $0x0,(%r9)
  40908c:	sub    $0x1,%r9
  409090:	cmpb   $0x20,(%r9)
  409094:	je     409088 <bmeta_process+0x568>
  409096:	movzbl (%rbx),%edx
  409099:	mov    %rbx,0x0(%rbp)
  40909d:	and    $0xffffffdf,%edx
  4090a0:	cmp    $0x59,%dl
  4090a3:	jne    40992f <bmeta_process+0xe0f>
  4090a9:	lea    0x2237d8(%rip),%rax        # 62c888 <buf>
  4090b0:	mov    $0x3ff,%ebp
  4090b5:	xor    %r12d,%r12d
  4090b8:	mov    (%rax),%rdx
  4090bb:	xor    %eax,%eax
  4090bd:	lea    0x74(%rdx),%rbx
  4090c1:	lea    0x40(%rbx),%rdi
  4090c5:	mov    -0x70(%rbx),%esi
  4090c8:	xor    -0x74(%rbx),%esi
  4090cb:	xor    -0x6c(%rbx),%esi
  4090ce:	mov    -0x70(%rdi),%r14d
  4090d2:	lea    0x80(%rbx),%r15
  4090d9:	xor    -0x74(%rdi),%r14d
  4090dd:	xor    -0x68(%rbx),%esi
  4090e0:	prefetcht0 (%rbx)
  4090e3:	xor    -0x6c(%rdi),%r14d
  4090e7:	xor    -0x64(%rbx),%esi
  4090ea:	prefetcht0 (%rdi)
  4090ed:	xor    -0x68(%rdi),%r14d
  4090f1:	xor    -0x60(%rbx),%esi
  4090f4:	prefetcht0 (%r15)
  4090f8:	xor    -0x64(%rdi),%r14d
  4090fc:	xor    -0x5c(%rbx),%esi
  4090ff:	xor    -0x60(%rdi),%r14d
  409103:	xor    -0x58(%rbx),%esi
  409106:	xor    -0x5c(%rdi),%r14d
  40910a:	xor    -0x54(%rbx),%esi
  40910d:	xor    -0x58(%rdi),%r14d
  409111:	xor    -0x50(%rbx),%esi
  409114:	xor    -0x54(%rdi),%r14d
  409118:	xor    -0x4c(%rbx),%esi
  40911b:	xor    -0x50(%rdi),%r14d
  40911f:	xor    -0x48(%rbx),%esi
  409122:	xor    -0x4c(%rdi),%r14d
  409126:	xor    -0x44(%rbx),%esi
  409129:	xor    -0x48(%rdi),%r14d
  40912d:	xor    -0x40(%rbx),%esi
  409130:	xor    -0x44(%rdi),%r14d
  409134:	xor    -0x3c(%rbx),%esi
  409137:	xor    -0x40(%rdi),%r14d
  40913b:	xor    -0x38(%rbx),%esi
  40913e:	xor    -0x3c(%rdi),%r14d
  409142:	mov    -0x70(%r15),%r10d
  409146:	xor    -0x38(%rdi),%r14d
  40914a:	xor    -0x74(%r15),%r10d
  40914e:	xor    %esi,%eax
  409150:	xor    %r14d,%eax
  409153:	xor    -0x6c(%r15),%r10d
  409157:	add    $0xc0,%r12d
  40915e:	xor    -0x68(%r15),%r10d
  409162:	sub    $0x30,%ebp
  409165:	add    $0xc0,%rbx
  40916c:	xor    -0x64(%r15),%r10d
  409170:	xor    -0x60(%r15),%r10d
  409174:	xor    -0x5c(%r15),%r10d
  409178:	xor    -0x58(%r15),%r10d
  40917c:	xor    -0x54(%r15),%r10d
  409180:	xor    -0x50(%r15),%r10d
  409184:	xor    -0x4c(%r15),%r10d
  409188:	xor    -0x48(%r15),%r10d
  40918c:	xor    -0x44(%r15),%r10d
  409190:	xor    -0x40(%r15),%r10d
  409194:	xor    -0x3c(%r15),%r10d
  409198:	xor    -0x38(%r15),%r10d
  40919c:	xor    %r10d,%eax
  40919f:	cmp    $0xfc0,%r12d
  4091a6:	jne    4090c1 <bmeta_process+0x5a1>
  4091ac:	lea    0x0(,%rbp,4),%r11d
  4091b4:	mov    $0xfc4,%ecx
  4091b9:	xor    0xfc0(%rdx),%eax
  4091bf:	lea    0xfc0(%r11),%r8d
  4091c6:	sub    $0x4,%r11d
  4091ca:	shr    $0x2,%r11d
  4091ce:	and    $0x7,%r11d
  4091d2:	cmp    %r8d,%ecx
  4091d5:	je     409293 <bmeta_process+0x773>
  4091db:	test   %r11d,%r11d
  4091de:	je     409250 <bmeta_process+0x730>
  4091e0:	cmp    $0x1,%r11d
  4091e4:	je     40923b <bmeta_process+0x71b>
  4091e6:	cmp    $0x2,%r11d
  4091ea:	je     409233 <bmeta_process+0x713>
  4091ec:	cmp    $0x3,%r11d
  4091f0:	je     409229 <bmeta_process+0x709>
  4091f2:	cmp    $0x4,%r11d
  4091f6:	je     409221 <bmeta_process+0x701>
  4091f8:	cmp    $0x5,%r11d
  4091fc:	je     409219 <bmeta_process+0x6f9>
  4091fe:	cmp    $0x6,%r11d
  409202:	je     40920f <bmeta_process+0x6ef>
  409204:	xor    0xfc4(%rdx),%eax
  40920a:	mov    $0xfc8,%ecx
  40920f:	mov    %ecx,%r9d
  409212:	add    $0x4,%ecx
  409215:	xor    (%rdx,%r9,1),%eax
  409219:	mov    %ecx,%ebx
  40921b:	add    $0x4,%ecx
  40921e:	xor    (%rdx,%rbx,1),%eax
  409221:	mov    %ecx,%ebp
  409223:	add    $0x4,%ecx
  409226:	xor    (%rdx,%rbp,1),%eax
  409229:	mov    %ecx,%r12d
  40922c:	add    $0x4,%ecx
  40922f:	xor    (%rdx,%r12,1),%eax
  409233:	mov    %ecx,%esi
  409235:	add    $0x4,%ecx
  409238:	xor    (%rdx,%rsi,1),%eax
  40923b:	mov    %ecx,%edi
  40923d:	add    $0x4,%ecx
  409240:	xor    (%rdx,%rdi,1),%eax
  409243:	cmp    %r8d,%ecx
  409246:	je     409293 <bmeta_process+0x773>
  409248:	nopl   0x0(%rax,%rax,1)
  409250:	mov    %ecx,%r14d
  409253:	lea    0x4(%rcx),%r15d
  409257:	lea    0x8(%rcx),%r10d
  40925b:	xor    (%rdx,%r14,1),%eax
  40925f:	lea    0xc(%rcx),%r11d
  409263:	lea    0x10(%rcx),%r9d
  409267:	xor    (%rdx,%r15,1),%eax
  40926b:	lea    0x14(%rcx),%ebx
  40926e:	lea    0x18(%rcx),%ebp
  409271:	xor    (%rdx,%r10,1),%eax
  409275:	lea    0x1c(%rcx),%r12d
  409279:	add    $0x20,%ecx
  40927c:	xor    (%rdx,%r11,1),%eax
  409280:	xor    (%rdx,%r9,1),%eax
  409284:	xor    (%rdx,%rbx,1),%eax
  409287:	xor    (%rdx,%rbp,1),%eax
  40928a:	xor    (%rdx,%r12,1),%eax
  40928e:	cmp    %r8d,%ecx
  409291:	jne    409250 <bmeta_process+0x730>
  409293:	mov    0x14(%rsp),%ecx
  409297:	lea    0x1000(%rdx),%rsi
  40929e:	mov    %ecx,%r8d
  4092a1:	sub    $0x1000,%r8d
  4092a8:	je     409381 <bmeta_process+0x861>
  4092ae:	lea    -0x1001(%rcx),%edi
  4092b4:	xor    (%rsi),%eax
  4092b6:	mov    $0x4,%r14d
  4092bc:	shr    $0x2,%edi
  4092bf:	and    $0x7,%edi
  4092c2:	cmp    $0x4,%r8d
  4092c6:	jbe    409381 <bmeta_process+0x861>
  4092cc:	test   %edi,%edi
  4092ce:	je     40933c <bmeta_process+0x81c>
  4092d0:	cmp    $0x1,%edi
  4092d3:	je     40932d <bmeta_process+0x80d>
  4092d5:	cmp    $0x2,%edi
  4092d8:	je     409323 <bmeta_process+0x803>
  4092da:	cmp    $0x3,%edi
  4092dd:	je     409318 <bmeta_process+0x7f8>
  4092df:	cmp    $0x4,%edi
  4092e2:	je     40930d <bmeta_process+0x7ed>
  4092e4:	cmp    $0x5,%edi
  4092e7:	je     409302 <bmeta_process+0x7e2>
  4092e9:	cmp    $0x6,%edi
  4092ec:	je     4092f7 <bmeta_process+0x7d7>
  4092ee:	xor    0x4(%rsi),%eax
  4092f1:	mov    $0x8,%r14d
  4092f7:	mov    %r14d,%r15d
  4092fa:	add    $0x4,%r14d
  4092fe:	xor    (%rsi,%r15,1),%eax
  409302:	mov    %r14d,%r10d
  409305:	add    $0x4,%r14d
  409309:	xor    (%rsi,%r10,1),%eax
  40930d:	mov    %r14d,%r11d
  409310:	add    $0x4,%r14d
  409314:	xor    (%rsi,%r11,1),%eax
  409318:	mov    %r14d,%r9d
  40931b:	add    $0x4,%r14d
  40931f:	xor    (%rsi,%r9,1),%eax
  409323:	mov    %r14d,%ebx
  409326:	add    $0x4,%r14d
  40932a:	xor    (%rsi,%rbx,1),%eax
  40932d:	mov    %r14d,%ebp
  409330:	add    $0x4,%r14d
  409334:	xor    (%rsi,%rbp,1),%eax
  409337:	cmp    %r14d,%r8d
  40933a:	jbe    409381 <bmeta_process+0x861>
  40933c:	mov    %r14d,%r12d
  40933f:	lea    0x4(%r14),%ecx
  409343:	lea    0x8(%r14),%edi
  409347:	xor    (%rsi,%r12,1),%eax
  40934b:	lea    0xc(%r14),%r15d
  40934f:	lea    0x10(%r14),%r10d
  409353:	xor    (%rsi,%rcx,1),%eax
  409356:	lea    0x14(%r14),%r11d
  40935a:	lea    0x18(%r14),%r9d
  40935e:	xor    (%rsi,%rdi,1),%eax
  409361:	lea    0x1c(%r14),%ebx
  409365:	add    $0x20,%r14d
  409369:	xor    (%rsi,%r15,1),%eax
  40936d:	xor    (%rsi,%r10,1),%eax
  409371:	xor    (%rsi,%r11,1),%eax
  409375:	xor    (%rsi,%r9,1),%eax
  409379:	xor    (%rsi,%rbx,1),%eax
  40937c:	cmp    %r14d,%r8d
  40937f:	ja     40933c <bmeta_process+0x81c>
  409381:	lea    0x2255d8(%rip),%r8        # 62e960 <bakfile_num>
  409388:	lea    -0x200(%r13),%esi
  40938f:	mov    %eax,0xffc(%rdx)
  409395:	xor    %ebx,%ebx
  409397:	mov    0x14(%rsp),%r12d
  40939c:	mov    %eax,(%rdx,%rsi,1)
  40939f:	mov    (%r8),%r11d
  4093a2:	test   %r11d,%r11d
  4093a5:	je     409905 <bmeta_process+0xde5>
  4093ab:	nopl   0x0(%rax,%rax,1)
  4093b0:	mov    %ebx,%esi
  4093b2:	mov    $0x40,%ebp
  4093b7:	mov    $0x1ef,%r15d
  4093bd:	shl    $0xc,%esi
  4093c0:	add    %r12,%rsi
  4093c3:	add    %rdx,%rsi
  4093c6:	lea    0x74(%rsi),%r14
  4093ca:	mov    -0x70(%r14),%eax
  4093ce:	lea    0xb4(%rsi),%rdi
  4093d5:	xor    -0x74(%r14),%eax
  4093d9:	prefetcht0 (%r14)
  4093dd:	xor    -0x6c(%r14),%eax
  4093e1:	xor    -0x68(%r14),%eax
  4093e5:	xor    -0x64(%r14),%eax
  4093e9:	xor    -0x60(%r14),%eax
  4093ed:	xor    -0x5c(%r14),%eax
  4093f1:	xor    -0x58(%r14),%eax
  4093f5:	xor    -0x54(%r14),%eax
  4093f9:	xor    -0x50(%r14),%eax
  4093fd:	xor    -0x4c(%r14),%eax
  409401:	xor    -0x48(%r14),%eax
  409405:	xor    -0x44(%r14),%eax
  409409:	xor    -0x40(%r14),%eax
  40940d:	xor    -0x3c(%r14),%eax
  409411:	xor    -0x38(%r14),%eax
  409415:	lea    0x40(%rdi),%r10
  409419:	mov    -0x70(%rdi),%ecx
  40941c:	xor    -0x74(%rdi),%ecx
  40941f:	xor    -0x6c(%rdi),%ecx
  409422:	mov    -0x70(%r10),%r9d
  409426:	lea    0x80(%rdi),%r8
  40942d:	xor    -0x74(%r10),%r9d
  409431:	xor    -0x68(%rdi),%ecx
  409434:	prefetcht0 (%rdi)
  409437:	xor    -0x6c(%r10),%r9d
  40943b:	xor    -0x64(%rdi),%ecx
  40943e:	prefetcht0 (%r10)
  409442:	xor    -0x68(%r10),%r9d
  409446:	xor    -0x60(%rdi),%ecx
  409449:	prefetcht0 (%r8)
  40944d:	xor    -0x64(%r10),%r9d
  409451:	xor    -0x5c(%rdi),%ecx
  409454:	xor    -0x60(%r10),%r9d
  409458:	xor    -0x58(%rdi),%ecx
  40945b:	xor    -0x5c(%r10),%r9d
  40945f:	xor    -0x54(%rdi),%ecx
  409462:	xor    -0x58(%r10),%r9d
  409466:	xor    -0x50(%rdi),%ecx
  409469:	xor    -0x54(%r10),%r9d
  40946d:	xor    -0x4c(%rdi),%ecx
  409470:	xor    -0x50(%r10),%r9d
  409474:	xor    -0x48(%rdi),%ecx
  409477:	xor    -0x4c(%r10),%r9d
  40947b:	xor    -0x44(%rdi),%ecx
  40947e:	xor    -0x48(%r10),%r9d
  409482:	xor    -0x40(%rdi),%ecx
  409485:	xor    -0x44(%r10),%r9d
  409489:	xor    -0x3c(%rdi),%ecx
  40948c:	xor    -0x40(%r10),%r9d
  409490:	xor    -0x38(%rdi),%ecx
  409493:	xor    -0x3c(%r10),%r9d
  409497:	mov    -0x70(%r8),%r14d
  40949b:	xor    -0x38(%r10),%r9d
  40949f:	xor    -0x74(%r8),%r14d
  4094a3:	xor    %ecx,%eax
  4094a5:	xor    %r9d,%eax
  4094a8:	xor    -0x6c(%r8),%r14d
  4094ac:	add    $0xc0,%ebp
  4094b2:	xor    -0x68(%r8),%r14d
  4094b6:	sub    $0x30,%r15d
  4094ba:	add    $0xc0,%rdi
  4094c1:	xor    -0x64(%r8),%r14d
  4094c5:	xor    -0x60(%r8),%r14d
  4094c9:	xor    -0x5c(%r8),%r14d
  4094cd:	xor    -0x58(%r8),%r14d
  4094d1:	xor    -0x54(%r8),%r14d
  4094d5:	xor    -0x50(%r8),%r14d
  4094d9:	xor    -0x4c(%r8),%r14d
  4094dd:	xor    -0x48(%r8),%r14d
  4094e1:	xor    -0x44(%r8),%r14d
  4094e5:	xor    -0x40(%r8),%r14d
  4094e9:	xor    -0x3c(%r8),%r14d
  4094ed:	xor    -0x38(%r8),%r14d
  4094f1:	xor    %r14d,%eax
  4094f4:	cmp    $0x7c0,%ebp
  4094fa:	jne    409415 <bmeta_process+0x8f5>
  409500:	lea    0x0(,%r15,4),%ebp
  409508:	mov    $0x7c4,%ecx
  40950d:	xor    0x7c0(%rsi),%eax
  409513:	lea    0x7c0(%rbp),%r15d
  40951a:	sub    $0x4,%ebp
  40951d:	shr    $0x2,%ebp
  409520:	and    $0x7,%ebp
  409523:	cmp    %r15d,%ecx
  409526:	je     4095e1 <bmeta_process+0xac1>
  40952c:	test   %ebp,%ebp
  40952e:	je     4095a0 <bmeta_process+0xa80>
  409530:	cmp    $0x1,%ebp
  409533:	je     409589 <bmeta_process+0xa69>
  409535:	cmp    $0x2,%ebp
  409538:	je     40957f <bmeta_process+0xa5f>
  40953a:	cmp    $0x3,%ebp
  40953d:	je     409575 <bmeta_process+0xa55>
  40953f:	cmp    $0x4,%ebp
  409542:	je     40956b <bmeta_process+0xa4b>
  409544:	cmp    $0x5,%ebp
  409547:	je     409561 <bmeta_process+0xa41>
  409549:	cmp    $0x6,%ebp
  40954c:	je     409559 <bmeta_process+0xa39>
  40954e:	xor    0x7c4(%rsi),%eax
  409554:	mov    $0x7c8,%ecx
  409559:	mov    %ecx,%edi
  40955b:	add    $0x4,%ecx
  40955e:	xor    (%rsi,%rdi,1),%eax
  409561:	mov    %ecx,%r10d
  409564:	add    $0x4,%ecx
  409567:	xor    (%rsi,%r10,1),%eax
  40956b:	mov    %ecx,%r9d
  40956e:	add    $0x4,%ecx
  409571:	xor    (%rsi,%r9,1),%eax
  409575:	mov    %ecx,%r8d
  409578:	add    $0x4,%ecx
  40957b:	xor    (%rsi,%r8,1),%eax
  40957f:	mov    %ecx,%r14d
  409582:	add    $0x4,%ecx
  409585:	xor    (%rsi,%r14,1),%eax
  409589:	mov    %ecx,%ebp
  40958b:	add    $0x4,%ecx
  40958e:	xor    (%rsi,%rbp,1),%eax
  409591:	cmp    %r15d,%ecx
  409594:	je     4095e1 <bmeta_process+0xac1>
  409596:	nopw   %cs:0x0(%rax,%rax,1)
  4095a0:	mov    %ecx,%edi
  4095a2:	lea    0x4(%rcx),%r10d
  4095a6:	lea    0x8(%rcx),%r9d
  4095aa:	xor    (%rsi,%rdi,1),%eax
  4095ad:	lea    0xc(%rcx),%r8d
  4095b1:	lea    0x10(%rcx),%r14d
  4095b5:	xor    (%rsi,%r10,1),%eax
  4095b9:	lea    0x14(%rcx),%ebp
  4095bc:	lea    0x18(%rcx),%edi
  4095bf:	xor    (%rsi,%r9,1),%eax
  4095c3:	lea    0x1c(%rcx),%r10d
  4095c7:	add    $0x20,%ecx
  4095ca:	xor    (%rsi,%r8,1),%eax
  4095ce:	xor    (%rsi,%r14,1),%eax
  4095d2:	xor    (%rsi,%rbp,1),%eax
  4095d5:	xor    (%rsi,%rdi,1),%eax
  4095d8:	xor    (%rsi,%r10,1),%eax
  4095dc:	cmp    %r15d,%ecx
  4095df:	jne    4095a0 <bmeta_process+0xa80>
  4095e1:	mov    0x810(%rsi),%ecx
  4095e7:	xor    0x814(%rsi),%ecx
  4095ed:	lea    0x800(%rsi),%r15
  4095f4:	xor    0x80c(%rsi),%ecx
  4095fa:	lea    0x40(%rsi),%r8
  4095fe:	mov    $0x40,%r9d
  409604:	xor    0x808(%rsi),%ecx
  40960a:	mov    $0x1f0,%r14d
  409610:	prefetcht0 0x874(%rsi)
  409617:	xor    0x800(%rsi),%ecx
  40961d:	xor    0x804(%rsi),%ecx
  409623:	xor    0x818(%rsi),%ecx
  409629:	xor    0x81c(%rsi),%ecx
  40962f:	xor    0x820(%rsi),%ecx
  409635:	xor    0x824(%rsi),%ecx
  40963b:	xor    0x828(%rsi),%ecx
  409641:	xor    0x82c(%rsi),%ecx
  409647:	xor    0x830(%rsi),%ecx
  40964d:	xor    0x834(%rsi),%ecx
  409653:	xor    0x838(%rsi),%ecx
  409659:	xor    0x83c(%rsi),%ecx
  40965f:	xor    %eax,%ecx
  409661:	mov    0x810(%r8),%eax
  409668:	xor    0x814(%r8),%eax
  40966f:	prefetcht0 0x874(%r8)
  409677:	xor    0x80c(%r8),%eax
  40967e:	mov    0x850(%r8),%ebp
  409685:	prefetcht0 0x8b4(%r8)
  40968d:	xor    0x854(%r8),%ebp
  409694:	xor    0x808(%r8),%eax
  40969b:	prefetcht0 0x8f4(%r8)
  4096a3:	xor    0x84c(%r8),%ebp
  4096aa:	xor    0x800(%r8),%eax
  4096b1:	xor    0x848(%r8),%ebp
  4096b8:	xor    0x804(%r8),%eax
  4096bf:	xor    0x840(%r8),%ebp
  4096c6:	xor    0x818(%r8),%eax
  4096cd:	xor    0x844(%r8),%ebp
  4096d4:	xor    0x81c(%r8),%eax
  4096db:	xor    0x858(%r8),%ebp
  4096e2:	xor    0x820(%r8),%eax
  4096e9:	xor    0x85c(%r8),%ebp
  4096f0:	xor    0x824(%r8),%eax
  4096f7:	xor    0x860(%r8),%ebp
  4096fe:	xor    0x828(%r8),%eax
  409705:	xor    0x864(%r8),%ebp
  40970c:	xor    0x82c(%r8),%eax
  409713:	xor    0x868(%r8),%ebp
  40971a:	xor    0x830(%r8),%eax
  409721:	xor    0x86c(%r8),%ebp
  409728:	xor    0x834(%r8),%eax
  40972f:	xor    0x870(%r8),%ebp
  409736:	xor    0x838(%r8),%eax
  40973d:	xor    0x874(%r8),%ebp
  409744:	xor    0x83c(%r8),%eax
  40974b:	xor    0x878(%r8),%ebp
  409752:	mov    0x890(%r8),%edi
  409759:	xor    0x87c(%r8),%ebp
  409760:	xor    0x894(%r8),%edi
  409767:	xor    %eax,%ecx
  409769:	xor    %ebp,%ecx
  40976b:	xor    0x88c(%r8),%edi
  409772:	add    $0xc0,%r9d
  409779:	xor    0x888(%r8),%edi
  409780:	sub    $0x30,%r14d
  409784:	add    $0xc0,%r8
  40978b:	xor    0x7c0(%r8),%edi
  409792:	xor    0x7c4(%r8),%edi
  409799:	xor    0x7d8(%r8),%edi
  4097a0:	xor    0x7dc(%r8),%edi
  4097a7:	xor    0x7e0(%r8),%edi
  4097ae:	xor    0x7e4(%r8),%edi
  4097b5:	xor    0x7e8(%r8),%edi
  4097bc:	xor    0x7ec(%r8),%edi
  4097c3:	xor    0x7f0(%r8),%edi
  4097ca:	xor    0x7f4(%r8),%edi
  4097d1:	xor    0x7f8(%r8),%edi
  4097d8:	xor    0x7fc(%r8),%edi
  4097df:	xor    %edi,%ecx
  4097e1:	cmp    $0x7c0,%r9d
  4097e8:	jne    409661 <bmeta_process+0xb41>
  4097ee:	lea    0x0(,%r14,4),%r9d
  4097f6:	mov    0xfc0(%rsi),%eax
  4097fc:	lea    0x7c0(%r9),%r10d
  409803:	sub    $0x4,%r9d
  409807:	shr    $0x2,%r9d
  40980b:	xor    %ecx,%eax
  40980d:	mov    $0x7c4,%ecx
  409812:	and    $0x7,%r9d
  409816:	cmp    %r10d,%ecx
  409819:	je     4098f3 <bmeta_process+0xdd3>
  40981f:	test   %r9d,%r9d
  409822:	je     4098b0 <bmeta_process+0xd90>
  409828:	cmp    $0x1,%r9d
  40982c:	je     409899 <bmeta_process+0xd79>
  40982e:	cmp    $0x2,%r9d
  409832:	je     40988b <bmeta_process+0xd6b>
  409834:	cmp    $0x3,%r9d
  409838:	je     40987f <bmeta_process+0xd5f>
  40983a:	cmp    $0x4,%r9d
  40983e:	je     409873 <bmeta_process+0xd53>
  409840:	cmp    $0x5,%r9d
  409844:	je     409865 <bmeta_process+0xd45>
  409846:	cmp    $0x6,%r9d
  40984a:	je     409857 <bmeta_process+0xd37>
  40984c:	xor    0xfc4(%rsi),%eax
  409852:	mov    $0x7c8,%ecx
  409857:	mov    %ecx,%r14d
  40985a:	add    $0x4,%ecx
  40985d:	xor    0x800(%rsi,%r14,1),%eax
  409865:	mov    %ecx,%r8d
  409868:	add    $0x4,%ecx
  40986b:	xor    0x800(%rsi,%r8,1),%eax
  409873:	mov    %ecx,%ebp
  409875:	add    $0x4,%ecx
  409878:	xor    0x800(%rsi,%rbp,1),%eax
  40987f:	mov    %ecx,%edi
  409881:	add    $0x4,%ecx
  409884:	xor    0x800(%rsi,%rdi,1),%eax
  40988b:	mov    %ecx,%r9d
  40988e:	add    $0x4,%ecx
  409891:	xor    0x800(%rsi,%r9,1),%eax
  409899:	mov    %ecx,%r14d
  40989c:	add    $0x4,%ecx
  40989f:	xor    0x800(%rsi,%r14,1),%eax
  4098a7:	cmp    %r10d,%ecx
  4098aa:	je     4098f3 <bmeta_process+0xdd3>
  4098ac:	nopl   0x0(%rax)
  4098b0:	mov    %ecx,%r8d
  4098b3:	lea    0x4(%rcx),%ebp
  4098b6:	lea    0x8(%rcx),%edi
  4098b9:	xor    (%r15,%r8,1),%eax
  4098bd:	lea    0xc(%rcx),%r9d
  4098c1:	lea    0x10(%rcx),%r14d
  4098c5:	xor    (%r15,%rbp,1),%eax
  4098c9:	lea    0x14(%rcx),%r8d
  4098cd:	lea    0x18(%rcx),%ebp
  4098d0:	xor    (%r15,%rdi,1),%eax
  4098d4:	lea    0x1c(%rcx),%edi
  4098d7:	add    $0x20,%ecx
  4098da:	xor    (%r15,%r9,1),%eax
  4098de:	xor    (%r15,%r14,1),%eax
  4098e2:	xor    (%r15,%r8,1),%eax
  4098e6:	xor    (%r15,%rbp,1),%eax
  4098ea:	xor    (%r15,%rdi,1),%eax
  4098ee:	cmp    %r10d,%ecx
  4098f1:	jne    4098b0 <bmeta_process+0xd90>
  4098f3:	add    $0x1,%ebx
  4098f6:	mov    %eax,0x7fc(%rsi)
  4098fc:	cmp    %r11d,%ebx
  4098ff:	jne    4093b0 <bmeta_process+0x890>
  409905:	lea    0x221b38(%rip),%r15        # 62b444 <file>
  40990c:	xor    %esi,%esi
  40990e:	mov    %r13d,%ecx
  409911:	mov    (%r15),%edi
  409914:	callq  404ee0 <os_file_write_by_offset@plt>
  409919:	test   %eax,%eax
  40991b:	jne    4099e7 <bmeta_process+0xec7>
  409921:	lea    0x6717(%rip),%rdi        # 41003f <__dso_handle+0x477>
  409928:	xor    %eax,%eax
  40992a:	callq  405180 <aq_printf_inner@plt>
  40992f:	mov    0x18(%rsp),%rsi
  409934:	test   %rsi,%rsi
  409937:	je     409943 <bmeta_process+0xe23>
  409939:	mov    0x8(%rsp),%rdi
  40993e:	callq  404fe0 <mem_free@plt>
  409943:	lea    0x221afa(%rip),%rdx        # 62b444 <file>
  40994a:	mov    (%rdx),%edi
  40994c:	add    $0x28,%rsp
  409950:	pop    %rbx
  409951:	pop    %rbp
  409952:	pop    %r12
  409954:	pop    %r13
  409956:	pop    %r14
  409958:	pop    %r15
  40995a:	jmpq   405120 <os_file_close@plt>
  40995f:	nop
  409960:	lea    0x67a6(%rip),%rdi        # 41010d <__dso_handle+0x545>
  409967:	mov    %rbp,%rsi
  40996a:	xor    %eax,%eax
  40996c:	callq  405180 <aq_printf_inner@plt>
  409971:	xor    %eax,%eax
  409973:	callq  406590 <db_mdf_exit>
  409978:	lea    0x222f09(%rip),%r9        # 62c888 <buf>
  40997f:	mov    (%r9),%rdx
  409982:	jmpq   408bcf <bmeta_process+0xaf>
  409987:	nopw   0x0(%rax,%rax,1)
  409990:	lea    0x6e21(%rip),%rdi        # 4107b8 <__dso_handle+0xbf0>
  409997:	xor    %eax,%eax
  409999:	callq  405180 <aq_printf_inner@plt>
  40999e:	jmpq   408e10 <bmeta_process+0x2f0>
  4099a3:	add    $0x28,%rsp
  4099a7:	pop    %rbx
  4099a8:	pop    %rbp
  4099a9:	pop    %r12
  4099ab:	pop    %r13
  4099ad:	pop    %r14
  4099af:	pop    %r15
  4099b1:	retq   
  4099b2:	lea    0x65c4(%rip),%rdi        # 40ff7d <__dso_handle+0x3b5>
  4099b9:	mov    %rbp,%rsi
  4099bc:	callq  405180 <aq_printf_inner@plt>
  4099c1:	xor    %eax,%eax
  4099c3:	callq  406590 <db_mdf_exit>
  4099c8:	jmpq   408b67 <bmeta_process+0x47>
  4099cd:	lea    0x6753(%rip),%rdi        # 410127 <__dso_handle+0x55f>
  4099d4:	xor    %eax,%eax
  4099d6:	callq  405180 <aq_printf_inner@plt>
  4099db:	xor    %eax,%eax
  4099dd:	callq  406590 <db_mdf_exit>
  4099e2:	jmpq   408c2f <bmeta_process+0x10f>
  4099e7:	lea    0x6666(%rip),%rdi        # 410054 <__dso_handle+0x48c>
  4099ee:	xor    %eax,%eax
  4099f0:	callq  405180 <aq_printf_inner@plt>
  4099f5:	jmpq   40992f <bmeta_process+0xe0f>
  4099fa:	lea    0x6593(%rip),%rdi        # 40ff94 <__dso_handle+0x3cc>
  409a01:	mov    %rbp,%rsi
  409a04:	xor    %eax,%eax
  409a06:	callq  405180 <aq_printf_inner@plt>
  409a0b:	xor    %eax,%eax
  409a0d:	callq  406590 <db_mdf_exit>
  409a12:	lea    0x221a2b(%rip),%rcx        # 62b444 <file>
  409a19:	mov    (%rcx),%edi
  409a1b:	jmpq   408b83 <bmeta_process+0x63>

0000000000409a20 <mdf_bkp_db_magic_udpate>:
  409a20:	push   %r14
  409a22:	lea    0x689d(%rip),%rcx        # 4102c6 <__dso_handle+0x6fe>
  409a29:	mov    %esi,%r14d
  409a2c:	lea    0x670b(%rip),%rsi        # 41013e <__dso_handle+0x576>
  409a33:	push   %r13
  409a35:	push   %r12
  409a37:	push   %rbp
  409a38:	mov    %rdi,%rbp
  409a3b:	push   %rbx
  409a3c:	lea    0x1a(%rdi),%rbx
  409a40:	sub    $0x1110,%rsp
  409a47:	mov    (%rdi),%rax
  409a4a:	mov    %rbx,%r8
  409a4d:	mov    %rsp,%rdi
  409a50:	lea    0x2c00(%rax),%rdx
  409a57:	xor    %eax,%eax
  409a59:	callq  404d40 <sprintf@plt>
  409a5e:	mov    %rsp,%rdi
  409a61:	callq  404ef0 <os_file_open_normal@plt>
  409a66:	cmp    $0xffffffff,%eax
  409a69:	mov    %eax,%r12d
  409a6c:	je     409e90 <mdf_bkp_db_magic_udpate+0x470>
  409a72:	movzwl 0x41c(%rbp),%ecx
  409a79:	lea    0x110(%rsp),%r13
  409a81:	xor    %esi,%esi
  409a83:	mov    %eax,%edi
  409a85:	mov    %r13,%rdx
  409a88:	callq  404f10 <os_file_read_by_offset_normal@plt>
  409a8d:	test   %eax,%eax
  409a8f:	je     409eb8 <mdf_bkp_db_magic_udpate+0x498>
  409a95:	mov    %r14d,0x118(%rsp)
  409a9d:	mov    0x4(%r13),%r9d
  409aa1:	lea    0x74(%r13),%rdx
  409aa5:	xor    0x0(%r13),%r9d
  409aa9:	lea    0xb4(%r13),%rsi
  409ab0:	mov    $0x40,%r8d
  409ab6:	mov    $0x1ef,%edi
  409abb:	prefetcht0 (%rdx)
  409abe:	xor    %r14d,%r9d
  409ac1:	xor    0xc(%r13),%r9d
  409ac5:	xor    0x10(%r13),%r9d
  409ac9:	xor    0x14(%r13),%r9d
  409acd:	xor    0x18(%r13),%r9d
  409ad1:	xor    0x1c(%r13),%r9d
  409ad5:	xor    0x20(%r13),%r9d
  409ad9:	xor    0x24(%r13),%r9d
  409add:	xor    0x28(%r13),%r9d
  409ae1:	xor    0x2c(%r13),%r9d
  409ae5:	xor    0x30(%r13),%r9d
  409ae9:	xor    0x34(%r13),%r9d
  409aed:	xor    0x38(%r13),%r9d
  409af1:	xor    0x3c(%r13),%r9d
  409af5:	lea    0x40(%rsi),%r10
  409af9:	mov    -0x70(%rsi),%ecx
  409afc:	xor    -0x74(%rsi),%ecx
  409aff:	xor    -0x6c(%rsi),%ecx
  409b02:	mov    -0x70(%r10),%r11d
  409b06:	lea    0x80(%rsi),%r14
  409b0d:	xor    -0x74(%r10),%r11d
  409b11:	xor    -0x68(%rsi),%ecx
  409b14:	prefetcht0 (%rsi)
  409b17:	xor    -0x6c(%r10),%r11d
  409b1b:	xor    -0x64(%rsi),%ecx
  409b1e:	prefetcht0 (%r10)
  409b22:	xor    -0x68(%r10),%r11d
  409b26:	xor    -0x60(%rsi),%ecx
  409b29:	prefetcht0 (%r14)
  409b2d:	xor    -0x64(%r10),%r11d
  409b31:	xor    -0x5c(%rsi),%ecx
  409b34:	xor    -0x60(%r10),%r11d
  409b38:	xor    -0x58(%rsi),%ecx
  409b3b:	xor    -0x5c(%r10),%r11d
  409b3f:	xor    -0x54(%rsi),%ecx
  409b42:	xor    -0x58(%r10),%r11d
  409b46:	xor    -0x50(%rsi),%ecx
  409b49:	xor    -0x54(%r10),%r11d
  409b4d:	xor    -0x4c(%rsi),%ecx
  409b50:	xor    -0x50(%r10),%r11d
  409b54:	xor    -0x48(%rsi),%ecx
  409b57:	xor    -0x4c(%r10),%r11d
  409b5b:	xor    -0x44(%rsi),%ecx
  409b5e:	xor    -0x48(%r10),%r11d
  409b62:	xor    -0x40(%rsi),%ecx
  409b65:	xor    -0x44(%r10),%r11d
  409b69:	xor    -0x3c(%rsi),%ecx
  409b6c:	xor    -0x40(%r10),%r11d
  409b70:	xor    -0x38(%rsi),%ecx
  409b73:	xor    -0x3c(%r10),%r11d
  409b77:	mov    -0x70(%r14),%eax
  409b7b:	xor    -0x38(%r10),%r11d
  409b7f:	xor    -0x74(%r14),%eax
  409b83:	xor    %ecx,%r9d
  409b86:	xor    %r11d,%r9d
  409b89:	xor    -0x6c(%r14),%eax
  409b8d:	add    $0xc0,%r8d
  409b94:	xor    -0x68(%r14),%eax
  409b98:	sub    $0x30,%edi
  409b9b:	add    $0xc0,%rsi
  409ba2:	xor    -0x64(%r14),%eax
  409ba6:	xor    -0x60(%r14),%eax
  409baa:	xor    -0x5c(%r14),%eax
  409bae:	xor    -0x58(%r14),%eax
  409bb2:	xor    -0x54(%r14),%eax
  409bb6:	xor    -0x50(%r14),%eax
  409bba:	xor    -0x4c(%r14),%eax
  409bbe:	xor    -0x48(%r14),%eax
  409bc2:	xor    -0x44(%r14),%eax
  409bc6:	xor    -0x40(%r14),%eax
  409bca:	xor    -0x3c(%r14),%eax
  409bce:	xor    -0x38(%r14),%eax
  409bd2:	xor    %eax,%r9d
  409bd5:	cmp    $0x7c0,%r8d
  409bdc:	jne    409af5 <mdf_bkp_db_magic_udpate+0xd5>
  409be2:	lea    0x0(,%rdi,4),%r8d
  409bea:	mov    $0x7c4,%edi
  409bef:	xor    0x8d0(%rsp),%r9d
  409bf7:	lea    0x7c0(%r8),%edx
  409bfe:	sub    $0x4,%r8d
  409c02:	shr    $0x2,%r8d
  409c06:	and    $0x7,%r8d
  409c0a:	cmp    %edx,%edi
  409c0c:	je     409d0b <mdf_bkp_db_magic_udpate+0x2eb>
  409c12:	test   %r8d,%r8d
  409c15:	je     409ca8 <mdf_bkp_db_magic_udpate+0x288>
  409c1b:	cmp    $0x1,%r8d
  409c1f:	je     409c90 <mdf_bkp_db_magic_udpate+0x270>
  409c21:	cmp    $0x2,%r8d
  409c25:	je     409c82 <mdf_bkp_db_magic_udpate+0x262>
  409c27:	cmp    $0x3,%r8d
  409c2b:	je     409c74 <mdf_bkp_db_magic_udpate+0x254>
  409c2d:	cmp    $0x4,%r8d
  409c31:	je     409c66 <mdf_bkp_db_magic_udpate+0x246>
  409c33:	cmp    $0x5,%r8d
  409c37:	je     409c59 <mdf_bkp_db_magic_udpate+0x239>
  409c39:	cmp    $0x6,%r8d
  409c3d:	je     409c4c <mdf_bkp_db_magic_udpate+0x22c>
  409c3f:	xor    0x8d4(%rsp),%r9d
  409c47:	mov    $0x7c8,%edi
  409c4c:	mov    %edi,%esi
  409c4e:	add    $0x4,%edi
  409c51:	xor    0x110(%rsp,%rsi,1),%r9d
  409c59:	mov    %edi,%ecx
  409c5b:	add    $0x4,%edi
  409c5e:	xor    0x110(%rsp,%rcx,1),%r9d
  409c66:	mov    %edi,%r10d
  409c69:	add    $0x4,%edi
  409c6c:	xor    0x110(%rsp,%r10,1),%r9d
  409c74:	mov    %edi,%r11d
  409c77:	add    $0x4,%edi
  409c7a:	xor    0x110(%rsp,%r11,1),%r9d
  409c82:	mov    %edi,%r14d
  409c85:	add    $0x4,%edi
  409c88:	xor    0x110(%rsp,%r14,1),%r9d
  409c90:	mov    %edi,%eax
  409c92:	add    $0x4,%edi
  409c95:	xor    0x110(%rsp,%rax,1),%r9d
  409c9d:	cmp    %edx,%edi
  409c9f:	je     409d0b <mdf_bkp_db_magic_udpate+0x2eb>
  409ca1:	nopl   0x0(%rax)
  409ca8:	mov    %edi,%r8d
  409cab:	lea    0x4(%rdi),%esi
  409cae:	lea    0x8(%rdi),%ecx
  409cb1:	xor    0x110(%rsp,%r8,1),%r9d
  409cb9:	lea    0xc(%rdi),%r10d
  409cbd:	lea    0x10(%rdi),%r11d
  409cc1:	xor    0x110(%rsp,%rsi,1),%r9d
  409cc9:	lea    0x14(%rdi),%r14d
  409ccd:	lea    0x18(%rdi),%eax
  409cd0:	xor    0x110(%rsp,%rcx,1),%r9d
  409cd8:	lea    0x1c(%rdi),%r8d
  409cdc:	add    $0x20,%edi
  409cdf:	xor    0x110(%rsp,%r10,1),%r9d
  409ce7:	xor    0x110(%rsp,%r11,1),%r9d
  409cef:	xor    0x110(%rsp,%r14,1),%r9d
  409cf7:	xor    0x110(%rsp,%rax,1),%r9d
  409cff:	xor    0x110(%rsp,%r8,1),%r9d
  409d07:	cmp    %edx,%edi
  409d09:	jne    409ca8 <mdf_bkp_db_magic_udpate+0x288>
  409d0b:	movzwl 0x41c(%rbp),%ecx
  409d12:	mov    %ecx,%edi
  409d14:	sub    $0x800,%edi
  409d1a:	je     409e2d <mdf_bkp_db_magic_udpate+0x40d>
  409d20:	lea    -0x801(%rcx),%edx
  409d26:	xor    0x910(%rsp),%r9d
  409d2e:	mov    $0x4,%ebp
  409d33:	shr    $0x2,%edx
  409d36:	and    $0x7,%edx
  409d39:	cmp    $0x4,%edi
  409d3c:	jbe    409e2d <mdf_bkp_db_magic_udpate+0x40d>
  409d42:	test   %edx,%edx
  409d44:	je     409dcb <mdf_bkp_db_magic_udpate+0x3ab>
  409d4a:	cmp    $0x1,%edx
  409d4d:	je     409db9 <mdf_bkp_db_magic_udpate+0x399>
  409d4f:	cmp    $0x2,%edx
  409d52:	je     409dac <mdf_bkp_db_magic_udpate+0x38c>
  409d54:	cmp    $0x3,%edx
  409d57:	je     409d9e <mdf_bkp_db_magic_udpate+0x37e>
  409d59:	cmp    $0x4,%edx
  409d5c:	je     409d90 <mdf_bkp_db_magic_udpate+0x370>
  409d5e:	cmp    $0x5,%edx
  409d61:	je     409d82 <mdf_bkp_db_magic_udpate+0x362>
  409d63:	cmp    $0x6,%edx
  409d66:	je     409d75 <mdf_bkp_db_magic_udpate+0x355>
  409d68:	xor    0x914(%rsp),%r9d
  409d70:	mov    $0x8,%ebp
  409d75:	mov    %ebp,%esi
  409d77:	add    $0x4,%ebp
  409d7a:	xor    0x910(%rsp,%rsi,1),%r9d
  409d82:	mov    %ebp,%r10d
  409d85:	add    $0x4,%ebp
  409d88:	xor    0x910(%rsp,%r10,1),%r9d
  409d90:	mov    %ebp,%r11d
  409d93:	add    $0x4,%ebp
  409d96:	xor    0x910(%rsp,%r11,1),%r9d
  409d9e:	mov    %ebp,%r14d
  409da1:	add    $0x4,%ebp
  409da4:	xor    0x910(%rsp,%r14,1),%r9d
  409dac:	mov    %ebp,%eax
  409dae:	add    $0x4,%ebp
  409db1:	xor    0x910(%rsp,%rax,1),%r9d
  409db9:	mov    %ebp,%r8d
  409dbc:	add    $0x4,%ebp
  409dbf:	xor    0x910(%rsp,%r8,1),%r9d
  409dc7:	cmp    %ebp,%edi
  409dc9:	jbe    409e2d <mdf_bkp_db_magic_udpate+0x40d>
  409dcb:	mov    %ebp,%edx
  409dcd:	lea    0x4(%rbp),%esi
  409dd0:	lea    0x8(%rbp),%r10d
  409dd4:	xor    0x910(%rsp,%rdx,1),%r9d
  409ddc:	lea    0xc(%rbp),%r11d
  409de0:	lea    0x10(%rbp),%r14d
  409de4:	xor    0x910(%rsp,%rsi,1),%r9d
  409dec:	lea    0x14(%rbp),%eax
  409def:	lea    0x18(%rbp),%r8d
  409df3:	xor    0x910(%rsp,%r10,1),%r9d
  409dfb:	lea    0x1c(%rbp),%edx
  409dfe:	add    $0x20,%ebp
  409e01:	xor    0x910(%rsp,%r11,1),%r9d
  409e09:	xor    0x910(%rsp,%r14,1),%r9d
  409e11:	xor    0x910(%rsp,%rax,1),%r9d
  409e19:	xor    0x910(%rsp,%r8,1),%r9d
  409e21:	xor    0x910(%rsp,%rdx,1),%r9d
  409e29:	cmp    %ebp,%edi
  409e2b:	ja     409dcb <mdf_bkp_db_magic_udpate+0x3ab>
  409e2d:	xor    %esi,%esi
  409e2f:	mov    %r13,%rdx
  409e32:	mov    %r12d,%edi
  409e35:	mov    %r9d,0x90c(%rsp)
  409e3d:	callq  405280 <os_file_write_by_offset_normal@plt>
  409e42:	test   %eax,%eax
  409e44:	je     409e68 <mdf_bkp_db_magic_udpate+0x448>
  409e46:	mov    %r12d,%edi
  409e49:	callq  405120 <os_file_close@plt>
  409e4e:	add    $0x1110,%rsp
  409e55:	mov    $0x1,%eax
  409e5a:	pop    %rbx
  409e5b:	pop    %rbp
  409e5c:	pop    %r12
  409e5e:	pop    %r13
  409e60:	pop    %r14
  409e62:	retq   
  409e63:	nopl   0x0(%rax,%rax,1)
  409e68:	lea    0x6d11(%rip),%rdi        # 410b80 <__dso_handle+0xfb8>
  409e6f:	mov    %rbx,%rsi
  409e72:	callq  405180 <aq_printf_inner@plt>
  409e77:	add    $0x1110,%rsp
  409e7e:	xor    %eax,%eax
  409e80:	pop    %rbx
  409e81:	pop    %rbp
  409e82:	pop    %r12
  409e84:	pop    %r13
  409e86:	pop    %r14
  409e88:	retq   
  409e89:	nopl   0x0(%rax)
  409e90:	lea    0x6c99(%rip),%rdi        # 410b30 <__dso_handle+0xf68>
  409e97:	mov    %rbx,%rsi
  409e9a:	xor    %eax,%eax
  409e9c:	callq  405180 <aq_printf_inner@plt>
  409ea1:	add    $0x1110,%rsp
  409ea8:	xor    %eax,%eax
  409eaa:	pop    %rbx
  409eab:	pop    %rbp
  409eac:	pop    %r12
  409eae:	pop    %r13
  409eb0:	pop    %r14
  409eb2:	retq   
  409eb3:	nopl   0x0(%rax,%rax,1)
  409eb8:	lea    0x6c99(%rip),%rdi        # 410b58 <__dso_handle+0xf90>
  409ebf:	mov    %rbx,%rsi
  409ec2:	callq  405180 <aq_printf_inner@plt>
  409ec7:	add    $0x1110,%rsp
  409ece:	xor    %eax,%eax
  409ed0:	pop    %rbx
  409ed1:	pop    %rbp
  409ed2:	pop    %r12
  409ed4:	pop    %r13
  409ed6:	pop    %r14
  409ed8:	retq   
  409ed9:	nopl   0x0(%rax)

0000000000409ee0 <mdf_bakset_huge_info_skip>:
  409ee0:	movzwl 0x4(%rsi),%r8d
  409ee5:	test   %r8d,%r8d
  409ee8:	je     409f22 <mdf_bakset_huge_info_skip+0x42>
  409eea:	xor    %ecx,%ecx
  409eec:	mov    $0x6,%eax
  409ef1:	nopl   0x0(%rax)
  409ef8:	mov    %eax,%edi
  409efa:	add    $0x1,%ecx
  409efd:	movzwl (%rsi,%rdi,1),%r9d
  409f02:	movzwl %cx,%r10d
  409f06:	cmp    %r10d,%r8d
  409f09:	lea    0x5(%r9,%rax,1),%eax
  409f0e:	ja     409ef8 <mdf_bakset_huge_info_skip+0x18>
  409f10:	add    $0x1ff,%eax
  409f15:	and    $0xfffffe00,%eax
  409f1a:	mov    %eax,(%rdx)
  409f1c:	mov    $0x1,%eax
  409f21:	retq   
  409f22:	mov    $0x200,%eax
  409f27:	jmp    409f1a <mdf_bakset_huge_info_skip+0x3a>
  409f29:	nopl   0x0(%rax)

0000000000409f30 <mdf_bakset_mpp_ctl_skip>:
  409f30:	movl   $0x0,(%rdx)
  409f36:	mov    0x3620(%rdi),%eax
  409f3c:	test   %eax,%eax
  409f3e:	je     409f56 <mdf_bakset_mpp_ctl_skip+0x26>
  409f40:	mov    0x1(%rsi),%ecx
  409f43:	add    $0x5,%ecx
  409f46:	add    $0x1ff,%rcx
  409f4d:	and    $0xfffffffffffffe00,%rcx
  409f54:	mov    %ecx,(%rdx)
  409f56:	mov    $0x1,%eax
  409f5b:	retq   
  409f5c:	nopl   0x0(%rax)

0000000000409f60 <mdf_bset_db_magic_update>:
  409f60:	push   %r15
  409f62:	mov    %ecx,%r15d
  409f65:	push   %r14
  409f67:	mov    %rdi,%r14
  409f6a:	push   %r13
  409f6c:	push   %r12
  409f6e:	mov    %rsi,%r12
  409f71:	push   %rbp
  409f72:	push   %rbx
  409f73:	sub    $0x28,%rsp
  409f77:	cmpw   $0xe,0x120(%rsi)
  409f7f:	mov    %edx,0xc(%rsp)
  409f83:	je     409f9a <mdf_bset_db_magic_update+0x3a>
  409f85:	lea    0x6b4c(%rip),%rdi        # 410ad8 <__dso_handle+0xf10>
  409f8c:	xor    %eax,%eax
  409f8e:	callq  405180 <aq_printf_inner@plt>
  409f93:	xor    %eax,%eax
  409f95:	callq  406590 <db_mdf_exit>
  409f9a:	mov    0xff8(%r12),%r13d
  409fa2:	lea    0x74(%r12),%rcx
  409fa7:	mov    %r15d,0x8(%r12)
  409fac:	mov    $0x3ff,%r8d
  409fb2:	xor    %edi,%edi
  409fb4:	xor    %eax,%eax
  409fb6:	lea    0x40(%rcx),%rsi
  409fba:	mov    -0x70(%rcx),%edx
  409fbd:	xor    -0x74(%rcx),%edx
  409fc0:	xor    -0x6c(%rcx),%edx
  409fc3:	mov    -0x70(%rsi),%ebx
  409fc6:	lea    0x80(%rcx),%rbp
  409fcd:	xor    -0x74(%rsi),%ebx
  409fd0:	xor    -0x68(%rcx),%edx
  409fd3:	prefetcht0 (%rcx)
  409fd6:	xor    -0x6c(%rsi),%ebx
  409fd9:	xor    -0x64(%rcx),%edx
  409fdc:	prefetcht0 (%rsi)
  409fdf:	xor    -0x68(%rsi),%ebx
  409fe2:	xor    -0x60(%rcx),%edx
  409fe5:	prefetcht0 0x0(%rbp)
  409fe9:	xor    -0x64(%rsi),%ebx
  409fec:	xor    -0x5c(%rcx),%edx
  409fef:	xor    -0x60(%rsi),%ebx
  409ff2:	xor    -0x58(%rcx),%edx
  409ff5:	xor    -0x5c(%rsi),%ebx
  409ff8:	xor    -0x54(%rcx),%edx
  409ffb:	xor    -0x58(%rsi),%ebx
  409ffe:	xor    -0x50(%rcx),%edx
  40a001:	xor    -0x54(%rsi),%ebx
  40a004:	xor    -0x4c(%rcx),%edx
  40a007:	xor    -0x50(%rsi),%ebx
  40a00a:	xor    -0x48(%rcx),%edx
  40a00d:	xor    -0x4c(%rsi),%ebx
  40a010:	xor    -0x44(%rcx),%edx
  40a013:	xor    -0x48(%rsi),%ebx
  40a016:	xor    -0x40(%rcx),%edx
  40a019:	xor    -0x44(%rsi),%ebx
  40a01c:	xor    -0x3c(%rcx),%edx
  40a01f:	xor    -0x40(%rsi),%ebx
  40a022:	xor    -0x38(%rcx),%edx
  40a025:	xor    -0x3c(%rsi),%ebx
  40a028:	mov    -0x70(%rbp),%r9d
  40a02c:	xor    -0x38(%rsi),%ebx
  40a02f:	xor    -0x74(%rbp),%r9d
  40a033:	xor    %edx,%eax
  40a035:	xor    %ebx,%eax
  40a037:	xor    -0x6c(%rbp),%r9d
  40a03b:	add    $0xc0,%edi
  40a041:	xor    -0x68(%rbp),%r9d
  40a045:	sub    $0x30,%r8d
  40a049:	add    $0xc0,%rcx
  40a050:	xor    -0x64(%rbp),%r9d
  40a054:	xor    -0x60(%rbp),%r9d
  40a058:	xor    -0x5c(%rbp),%r9d
  40a05c:	xor    -0x58(%rbp),%r9d
  40a060:	xor    -0x54(%rbp),%r9d
  40a064:	xor    -0x50(%rbp),%r9d
  40a068:	xor    -0x4c(%rbp),%r9d
  40a06c:	xor    -0x48(%rbp),%r9d
  40a070:	xor    -0x44(%rbp),%r9d
  40a074:	xor    -0x40(%rbp),%r9d
  40a078:	xor    -0x3c(%rbp),%r9d
  40a07c:	xor    -0x38(%rbp),%r9d
  40a080:	xor    %r9d,%eax
  40a083:	cmp    $0xfc0,%edi
  40a089:	jne    409fb6 <mdf_bset_db_magic_update+0x56>
  40a08f:	lea    0x0(,%r8,4),%r10d
  40a097:	mov    $0xfc4,%r8d
  40a09d:	xor    0xfc0(%r12),%eax
  40a0a5:	lea    0xfc0(%r10),%r11d
  40a0ac:	sub    $0x4,%r10d
  40a0b0:	shr    $0x2,%r10d
  40a0b4:	and    $0x7,%r10d
  40a0b8:	cmp    %r11d,%r8d
  40a0bb:	je     40a188 <mdf_bset_db_magic_update+0x228>
  40a0c1:	test   %r10d,%r10d
  40a0c4:	je     40a140 <mdf_bset_db_magic_update+0x1e0>
  40a0c6:	cmp    $0x1,%r10d
  40a0ca:	je     40a12f <mdf_bset_db_magic_update+0x1cf>
  40a0cc:	cmp    $0x2,%r10d
  40a0d0:	je     40a124 <mdf_bset_db_magic_update+0x1c4>
  40a0d2:	cmp    $0x3,%r10d
  40a0d6:	je     40a119 <mdf_bset_db_magic_update+0x1b9>
  40a0d8:	cmp    $0x4,%r10d
  40a0dc:	je     40a10e <mdf_bset_db_magic_update+0x1ae>
  40a0de:	cmp    $0x5,%r10d
  40a0e2:	je     40a103 <mdf_bset_db_magic_update+0x1a3>
  40a0e4:	cmp    $0x6,%r10d
  40a0e8:	je     40a0f8 <mdf_bset_db_magic_update+0x198>
  40a0ea:	xor    0xfc4(%r12),%eax
  40a0f2:	mov    $0xfc8,%r8d
  40a0f8:	mov    %r8d,%ecx
  40a0fb:	add    $0x4,%r8d
  40a0ff:	xor    (%r12,%rcx,1),%eax
  40a103:	mov    %r8d,%edi
  40a106:	add    $0x4,%r8d
  40a10a:	xor    (%r12,%rdi,1),%eax
  40a10e:	mov    %r8d,%edx
  40a111:	add    $0x4,%r8d
  40a115:	xor    (%r12,%rdx,1),%eax
  40a119:	mov    %r8d,%esi
  40a11c:	add    $0x4,%r8d
  40a120:	xor    (%r12,%rsi,1),%eax
  40a124:	mov    %r8d,%ebx
  40a127:	add    $0x4,%r8d
  40a12b:	xor    (%r12,%rbx,1),%eax
  40a12f:	mov    %r8d,%ebp
  40a132:	add    $0x4,%r8d
  40a136:	xor    (%r12,%rbp,1),%eax
  40a13a:	cmp    %r11d,%r8d
  40a13d:	je     40a188 <mdf_bset_db_magic_update+0x228>
  40a13f:	nop
  40a140:	mov    %r8d,%r9d
  40a143:	lea    0x4(%r8),%r10d
  40a147:	lea    0x8(%r8),%ecx
  40a14b:	xor    (%r12,%r9,1),%eax
  40a14f:	lea    0xc(%r8),%edi
  40a153:	lea    0x10(%r8),%edx
  40a157:	xor    (%r12,%r10,1),%eax
  40a15b:	lea    0x14(%r8),%esi
  40a15f:	lea    0x18(%r8),%ebx
  40a163:	xor    (%r12,%rcx,1),%eax
  40a167:	lea    0x1c(%r8),%ebp
  40a16b:	add    $0x20,%r8d
  40a16f:	xor    (%r12,%rdi,1),%eax
  40a173:	xor    (%r12,%rdx,1),%eax
  40a177:	xor    (%r12,%rsi,1),%eax
  40a17b:	xor    (%r12,%rbx,1),%eax
  40a17f:	xor    (%r12,%rbp,1),%eax
  40a183:	cmp    %r11d,%r8d
  40a186:	jne    40a140 <mdf_bset_db_magic_update+0x1e0>
  40a188:	mov    %r13d,%r8d
  40a18b:	lea    0x1000(%r12),%r11
  40a193:	sub    $0x1000,%r8d
  40a19a:	je     40a284 <mdf_bset_db_magic_update+0x324>
  40a1a0:	lea    -0x1001(%r13),%r9d
  40a1a7:	xor    (%r11),%eax
  40a1aa:	mov    $0x4,%r10d
  40a1b0:	shr    $0x2,%r9d
  40a1b4:	and    $0x7,%r9d
  40a1b8:	cmp    $0x4,%r8d
  40a1bc:	jbe    40a284 <mdf_bset_db_magic_update+0x324>
  40a1c2:	test   %r9d,%r9d
  40a1c5:	je     40a23c <mdf_bset_db_magic_update+0x2dc>
  40a1c7:	cmp    $0x1,%r9d
  40a1cb:	je     40a22c <mdf_bset_db_magic_update+0x2cc>
  40a1cd:	cmp    $0x2,%r9d
  40a1d1:	je     40a221 <mdf_bset_db_magic_update+0x2c1>
  40a1d3:	cmp    $0x3,%r9d
  40a1d7:	je     40a216 <mdf_bset_db_magic_update+0x2b6>
  40a1d9:	cmp    $0x4,%r9d
  40a1dd:	je     40a20b <mdf_bset_db_magic_update+0x2ab>
  40a1df:	cmp    $0x5,%r9d
  40a1e3:	je     40a200 <mdf_bset_db_magic_update+0x2a0>
  40a1e5:	cmp    $0x6,%r9d
  40a1e9:	je     40a1f5 <mdf_bset_db_magic_update+0x295>
  40a1eb:	xor    0x4(%r11),%eax
  40a1ef:	mov    $0x8,%r10d
  40a1f5:	mov    %r10d,%ecx
  40a1f8:	add    $0x4,%r10d
  40a1fc:	xor    (%r11,%rcx,1),%eax
  40a200:	mov    %r10d,%edi
  40a203:	add    $0x4,%r10d
  40a207:	xor    (%r11,%rdi,1),%eax
  40a20b:	mov    %r10d,%edx
  40a20e:	add    $0x4,%r10d
  40a212:	xor    (%r11,%rdx,1),%eax
  40a216:	mov    %r10d,%esi
  40a219:	add    $0x4,%r10d
  40a21d:	xor    (%r11,%rsi,1),%eax
  40a221:	mov    %r10d,%ebx
  40a224:	add    $0x4,%r10d
  40a228:	xor    (%r11,%rbx,1),%eax
  40a22c:	mov    %r10d,%ebp
  40a22f:	add    $0x4,%r10d
  40a233:	xor    (%r11,%rbp,1),%eax
  40a237:	cmp    %r10d,%r8d
  40a23a:	jbe    40a284 <mdf_bset_db_magic_update+0x324>
  40a23c:	mov    %r10d,%r9d
  40a23f:	lea    0x4(%r10),%ecx
  40a243:	lea    0x8(%r10),%edi
  40a247:	xor    (%r11,%r9,1),%eax
  40a24b:	lea    0xc(%r10),%edx
  40a24f:	lea    0x10(%r10),%esi
  40a253:	xor    (%r11,%rcx,1),%eax
  40a257:	lea    0x14(%r10),%ebx
  40a25b:	lea    0x18(%r10),%ebp
  40a25f:	xor    (%r11,%rdi,1),%eax
  40a263:	lea    0x1c(%r10),%r9d
  40a267:	add    $0x20,%r10d
  40a26b:	xor    (%r11,%rdx,1),%eax
  40a26f:	xor    (%r11,%rsi,1),%eax
  40a273:	xor    (%r11,%rbx,1),%eax
  40a277:	xor    (%r11,%rbp,1),%eax
  40a27b:	xor    (%r11,%r9,1),%eax
  40a27f:	cmp    %r10d,%r8d
  40a282:	ja     40a23c <mdf_bset_db_magic_update+0x2dc>
  40a284:	mov    0xc(%rsp),%r11d
  40a289:	mov    0x3578(%r14),%rdi
  40a290:	mov    %eax,0xffc(%r12)
  40a298:	test   %rdi,%rdi
  40a29b:	mov    %eax,-0x200(%r12,%r11,1)
  40a2a3:	je     40a5de <mdf_bset_db_magic_update+0x67e>
  40a2a9:	nopl   0x0(%rax)
  40a2b0:	mov    %r13d,%esi
  40a2b3:	mov    $0x40,%r10d
  40a2b9:	mov    $0x1ef,%ebp
  40a2be:	lea    (%r12,%rsi,1),%rbx
  40a2c2:	mov    %r15d,0x8(%r12,%rsi,1)
  40a2c7:	mov    0x4(%rbx),%eax
  40a2ca:	lea    0x74(%rbx),%r8
  40a2ce:	lea    0xb4(%rbx),%rcx
  40a2d5:	prefetcht0 (%r8)
  40a2d9:	xor    %r15d,%eax
  40a2dc:	xor    (%rbx),%eax
  40a2de:	xor    0xc(%rbx),%eax
  40a2e1:	xor    0x10(%rbx),%eax
  40a2e4:	xor    0x14(%rbx),%eax
  40a2e7:	xor    0x18(%rbx),%eax
  40a2ea:	xor    0x1c(%rbx),%eax
  40a2ed:	xor    0x20(%rbx),%eax
  40a2f0:	xor    0x24(%rbx),%eax
  40a2f3:	xor    0x28(%rbx),%eax
  40a2f6:	xor    0x2c(%rbx),%eax
  40a2f9:	xor    0x30(%rbx),%eax
  40a2fc:	xor    0x34(%rbx),%eax
  40a2ff:	xor    0x38(%rbx),%eax
  40a302:	xor    0x3c(%rbx),%eax
  40a305:	mov    -0x70(%rcx),%edx
  40a308:	xor    -0x6c(%rcx),%edx
  40a30b:	lea    0x40(%rcx),%r9
  40a30f:	xor    -0x74(%rcx),%edx
  40a312:	mov    -0x70(%r9),%r11d
  40a316:	prefetcht0 (%rcx)
  40a319:	xor    -0x68(%rcx),%edx
  40a31c:	xor    -0x6c(%r9),%r11d
  40a320:	prefetcht0 (%r9)
  40a324:	xor    -0x64(%rcx),%edx
  40a327:	xor    -0x74(%r9),%r11d
  40a32b:	xor    -0x60(%rcx),%edx
  40a32e:	xor    -0x68(%r9),%r11d
  40a332:	xor    -0x5c(%rcx),%edx
  40a335:	xor    -0x64(%r9),%r11d
  40a339:	xor    -0x58(%rcx),%edx
  40a33c:	xor    -0x60(%r9),%r11d
  40a340:	xor    -0x54(%rcx),%edx
  40a343:	xor    -0x5c(%r9),%r11d
  40a347:	xor    -0x50(%rcx),%edx
  40a34a:	xor    -0x58(%r9),%r11d
  40a34e:	xor    -0x4c(%rcx),%edx
  40a351:	xor    -0x54(%r9),%r11d
  40a355:	xor    -0x48(%rcx),%edx
  40a358:	xor    -0x50(%r9),%r11d
  40a35c:	xor    -0x44(%rcx),%edx
  40a35f:	xor    -0x4c(%r9),%r11d
  40a363:	xor    -0x40(%rcx),%edx
  40a366:	xor    -0x48(%r9),%r11d
  40a36a:	xor    -0x3c(%rcx),%edx
  40a36d:	xor    -0x44(%r9),%r11d
  40a371:	xor    -0x38(%rcx),%edx
  40a374:	xor    -0x40(%r9),%r11d
  40a378:	xor    -0x3c(%r9),%r11d
  40a37c:	xor    -0x38(%r9),%r11d
  40a380:	xor    %edx,%eax
  40a382:	lea    0x80(%rcx),%rdx
  40a389:	mov    -0x70(%rdx),%r8d
  40a38d:	xor    -0x6c(%rdx),%r8d
  40a391:	xor    %r11d,%eax
  40a394:	prefetcht0 (%rdx)
  40a397:	xor    -0x74(%rdx),%r8d
  40a39b:	add    $0xc0,%r10d
  40a3a2:	sub    $0x30,%ebp
  40a3a5:	xor    -0x68(%rdx),%r8d
  40a3a9:	add    $0xc0,%rcx
  40a3b0:	xor    -0x64(%rdx),%r8d
  40a3b4:	xor    -0x60(%rdx),%r8d
  40a3b8:	xor    -0x5c(%rdx),%r8d
  40a3bc:	xor    -0x58(%rdx),%r8d
  40a3c0:	xor    -0x54(%rdx),%r8d
  40a3c4:	xor    -0x50(%rdx),%r8d
  40a3c8:	xor    -0x4c(%rdx),%r8d
  40a3cc:	xor    -0x48(%rdx),%r8d
  40a3d0:	xor    -0x44(%rdx),%r8d
  40a3d4:	xor    -0x40(%rdx),%r8d
  40a3d8:	xor    -0x3c(%rdx),%r8d
  40a3dc:	xor    -0x38(%rdx),%r8d
  40a3e0:	xor    %r8d,%eax
  40a3e3:	cmp    $0x7c0,%r10d
  40a3ea:	jne    40a305 <mdf_bset_db_magic_update+0x3a5>
  40a3f0:	lea    0x0(,%rbp,4),%r10d
  40a3f8:	mov    $0x7c4,%ecx
  40a3fd:	xor    0x7c0(%rbx),%eax
  40a403:	lea    0x7c0(%r10),%ebp
  40a40a:	sub    $0x4,%r10d
  40a40e:	shr    $0x2,%r10d
  40a412:	and    $0x7,%r10d
  40a416:	cmp    %ebp,%ecx
  40a418:	je     40a4d2 <mdf_bset_db_magic_update+0x572>
  40a41e:	test   %r10d,%r10d
  40a421:	je     40a490 <mdf_bset_db_magic_update+0x530>
  40a423:	cmp    $0x1,%r10d
  40a427:	je     40a482 <mdf_bset_db_magic_update+0x522>
  40a429:	cmp    $0x2,%r10d
  40a42d:	je     40a478 <mdf_bset_db_magic_update+0x518>
  40a42f:	cmp    $0x3,%r10d
  40a433:	je     40a46e <mdf_bset_db_magic_update+0x50e>
  40a435:	cmp    $0x4,%r10d
  40a439:	je     40a466 <mdf_bset_db_magic_update+0x506>
  40a43b:	cmp    $0x5,%r10d
  40a43f:	je     40a45c <mdf_bset_db_magic_update+0x4fc>
  40a441:	cmp    $0x6,%r10d
  40a445:	je     40a452 <mdf_bset_db_magic_update+0x4f2>
  40a447:	xor    0x7c4(%rbx),%eax
  40a44d:	mov    $0x7c8,%ecx
  40a452:	mov    %ecx,%r9d
  40a455:	add    $0x4,%ecx
  40a458:	xor    (%rbx,%r9,1),%eax
  40a45c:	mov    %ecx,%r11d
  40a45f:	add    $0x4,%ecx
  40a462:	xor    (%rbx,%r11,1),%eax
  40a466:	mov    %ecx,%edx
  40a468:	add    $0x4,%ecx
  40a46b:	xor    (%rbx,%rdx,1),%eax
  40a46e:	mov    %ecx,%r8d
  40a471:	add    $0x4,%ecx
  40a474:	xor    (%rbx,%r8,1),%eax
  40a478:	mov    %ecx,%r10d
  40a47b:	add    $0x4,%ecx
  40a47e:	xor    (%rbx,%r10,1),%eax
  40a482:	mov    %ecx,%r9d
  40a485:	add    $0x4,%ecx
  40a488:	xor    (%rbx,%r9,1),%eax
  40a48c:	cmp    %ebp,%ecx
  40a48e:	je     40a4d2 <mdf_bset_db_magic_update+0x572>
  40a490:	mov    %ecx,%r11d
  40a493:	lea    0x4(%rcx),%edx
  40a496:	lea    0x8(%rcx),%r8d
  40a49a:	xor    (%rbx,%r11,1),%eax
  40a49e:	lea    0xc(%rcx),%r10d
  40a4a2:	lea    0x10(%rcx),%r9d
  40a4a6:	xor    (%rbx,%rdx,1),%eax
  40a4a9:	lea    0x14(%rcx),%r11d
  40a4ad:	lea    0x18(%rcx),%edx
  40a4b0:	xor    (%rbx,%r8,1),%eax
  40a4b4:	lea    0x1c(%rcx),%r8d
  40a4b8:	add    $0x20,%ecx
  40a4bb:	xor    (%rbx,%r10,1),%eax
  40a4bf:	xor    (%rbx,%r9,1),%eax
  40a4c3:	xor    (%rbx,%r11,1),%eax
  40a4c7:	xor    (%rbx,%rdx,1),%eax
  40a4ca:	xor    (%rbx,%r8,1),%eax
  40a4ce:	cmp    %ebp,%ecx
  40a4d0:	jne    40a490 <mdf_bset_db_magic_update+0x530>
  40a4d2:	movzwl 0x41c(%rdi),%r9d
  40a4da:	lea    0x800(%r12,%rsi,1),%rbx
  40a4e2:	mov    %r9d,%ebp
  40a4e5:	sub    $0x800,%ebp
  40a4eb:	je     40a5c3 <mdf_bset_db_magic_update+0x663>
  40a4f1:	lea    -0x801(%r9),%ecx
  40a4f8:	xor    (%rbx),%eax
  40a4fa:	mov    $0x4,%r10d
  40a500:	shr    $0x2,%ecx
  40a503:	and    $0x7,%ecx
  40a506:	cmp    $0x4,%ebp
  40a509:	jbe    40a5c3 <mdf_bset_db_magic_update+0x663>
  40a50f:	test   %ecx,%ecx
  40a511:	je     40a57f <mdf_bset_db_magic_update+0x61f>
  40a513:	cmp    $0x1,%ecx
  40a516:	je     40a570 <mdf_bset_db_magic_update+0x610>
  40a518:	cmp    $0x2,%ecx
  40a51b:	je     40a565 <mdf_bset_db_magic_update+0x605>
  40a51d:	cmp    $0x3,%ecx
  40a520:	je     40a55b <mdf_bset_db_magic_update+0x5fb>
  40a522:	cmp    $0x4,%ecx
  40a525:	je     40a550 <mdf_bset_db_magic_update+0x5f0>
  40a527:	cmp    $0x5,%ecx
  40a52a:	je     40a546 <mdf_bset_db_magic_update+0x5e6>
  40a52c:	cmp    $0x6,%ecx
  40a52f:	nop
  40a530:	je     40a53b <mdf_bset_db_magic_update+0x5db>
  40a532:	xor    0x4(%rbx),%eax
  40a535:	mov    $0x8,%r10d
  40a53b:	mov    %r10d,%r11d
  40a53e:	add    $0x4,%r10d
  40a542:	xor    (%rbx,%r11,1),%eax
  40a546:	mov    %r10d,%edx
  40a549:	add    $0x4,%r10d
  40a54d:	xor    (%rbx,%rdx,1),%eax
  40a550:	mov    %r10d,%r8d
  40a553:	add    $0x4,%r10d
  40a557:	xor    (%rbx,%r8,1),%eax
  40a55b:	mov    %r10d,%ecx
  40a55e:	add    $0x4,%r10d
  40a562:	xor    (%rbx,%rcx,1),%eax
  40a565:	mov    %r10d,%r11d
  40a568:	add    $0x4,%r10d
  40a56c:	xor    (%rbx,%r11,1),%eax
  40a570:	mov    %r10d,%edx
  40a573:	add    $0x4,%r10d
  40a577:	xor    (%rbx,%rdx,1),%eax
  40a57a:	cmp    %r10d,%ebp
  40a57d:	jbe    40a5c3 <mdf_bset_db_magic_update+0x663>
  40a57f:	mov    %r10d,%r8d
  40a582:	lea    0x4(%r10),%ecx
  40a586:	lea    0x8(%r10),%r11d
  40a58a:	xor    (%rbx,%r8,1),%eax
  40a58e:	lea    0xc(%r10),%edx
  40a592:	lea    0x10(%r10),%r8d
  40a596:	xor    (%rbx,%rcx,1),%eax
  40a599:	lea    0x14(%r10),%ecx
  40a59d:	xor    (%rbx,%r11,1),%eax
  40a5a1:	lea    0x18(%r10),%r11d
  40a5a5:	xor    (%rbx,%rdx,1),%eax
  40a5a8:	lea    0x1c(%r10),%edx
  40a5ac:	add    $0x20,%r10d
  40a5b0:	xor    (%rbx,%r8,1),%eax
  40a5b4:	xor    (%rbx,%rcx,1),%eax
  40a5b7:	xor    (%rbx,%r11,1),%eax
  40a5bb:	xor    (%rbx,%rdx,1),%eax
  40a5be:	cmp    %r10d,%ebp
  40a5c1:	ja     40a57f <mdf_bset_db_magic_update+0x61f>
  40a5c3:	mov    0x440(%rdi),%rdi
  40a5ca:	add    %r9d,%r13d
  40a5cd:	mov    %eax,0x7fc(%r12,%rsi,1)
  40a5d5:	test   %rdi,%rdi
  40a5d8:	jne    40a2b0 <mdf_bset_db_magic_update+0x350>
  40a5de:	mov    0x3510(%r14),%ebx
  40a5e5:	test   %ebx,%ebx
  40a5e7:	je     40a709 <mdf_bset_db_magic_update+0x7a9>
  40a5ed:	mov    0x3590(%r14),%rax
  40a5f4:	lea    -0x1(%rbx),%ebp
  40a5f7:	mov    $0x1,%esi
  40a5fc:	and    $0x7,%ebp
  40a5ff:	movzwl 0x1244(%rax),%r10d
  40a607:	add    %r10d,%r13d
  40a60a:	cmp    %ebx,%esi
  40a60c:	je     40a709 <mdf_bset_db_magic_update+0x7a9>
  40a612:	test   %ebp,%ebp
  40a614:	je     40a8a9 <mdf_bset_db_magic_update+0x949>
  40a61a:	cmp    $0x1,%ebp
  40a61d:	je     40a6e5 <mdf_bset_db_magic_update+0x785>
  40a623:	cmp    $0x2,%ebp
  40a626:	je     40a6c9 <mdf_bset_db_magic_update+0x769>
  40a62c:	cmp    $0x3,%ebp
  40a62f:	nop
  40a630:	je     40a6ad <mdf_bset_db_magic_update+0x74d>
  40a632:	cmp    $0x4,%ebp
  40a635:	je     40a690 <mdf_bset_db_magic_update+0x730>
  40a637:	cmp    $0x5,%ebp
  40a63a:	je     40a674 <mdf_bset_db_magic_update+0x714>
  40a63c:	cmp    $0x6,%ebp
  40a63f:	nop
  40a640:	je     40a657 <mdf_bset_db_magic_update+0x6f7>
  40a642:	mov    0x1288(%rax),%rax
  40a649:	add    $0x1,%esi
  40a64c:	movzwl 0x1244(%rax),%r9d
  40a654:	add    %r9d,%r13d
  40a657:	test   %esi,%esi
  40a659:	je     40a9c8 <mdf_bset_db_magic_update+0xa68>
  40a65f:	mov    0x1288(%rax),%rax
  40a666:	movzwl 0x1244(%rax),%r8d
  40a66e:	add    $0x1,%esi
  40a671:	add    %r8d,%r13d
  40a674:	test   %esi,%esi
  40a676:	je     40a9bc <mdf_bset_db_magic_update+0xa5c>
  40a67c:	mov    0x1288(%rax),%rax
  40a683:	movzwl 0x1244(%rax),%ecx
  40a68a:	add    $0x1,%esi
  40a68d:	add    %ecx,%r13d
  40a690:	test   %esi,%esi
  40a692:	je     40a9b0 <mdf_bset_db_magic_update+0xa50>
  40a698:	mov    0x1288(%rax),%rax
  40a69f:	movzwl 0x1244(%rax),%r11d
  40a6a7:	add    $0x1,%esi
  40a6aa:	add    %r11d,%r13d
  40a6ad:	test   %esi,%esi
  40a6af:	je     40a9a4 <mdf_bset_db_magic_update+0xa44>
  40a6b5:	mov    0x1288(%rax),%rax
  40a6bc:	movzwl 0x1244(%rax),%edx
  40a6c3:	add    $0x1,%esi
  40a6c6:	add    %edx,%r13d
  40a6c9:	test   %esi,%esi
  40a6cb:	je     40a998 <mdf_bset_db_magic_update+0xa38>
  40a6d1:	mov    0x1288(%rax),%rax
  40a6d8:	movzwl 0x1244(%rax),%edi
  40a6df:	add    $0x1,%esi
  40a6e2:	add    %edi,%r13d
  40a6e5:	test   %esi,%esi
  40a6e7:	je     40a98c <mdf_bset_db_magic_update+0xa2c>
  40a6ed:	mov    0x1288(%rax),%rax
  40a6f4:	movzwl 0x1244(%rax),%ebp
  40a6fb:	add    $0x1,%esi
  40a6fe:	add    %ebp,%r13d
  40a701:	cmp    %ebx,%esi
  40a703:	jne    40a8a9 <mdf_bset_db_magic_update+0x949>
  40a709:	movzbl 0x2bf8(%r14),%ebx
  40a711:	and    $0xfffffffd,%ebx
  40a714:	cmp    $0x1,%bl
  40a717:	je     40a9fa <mdf_bset_db_magic_update+0xa9a>
  40a71d:	mov    0x18(%r14),%esi
  40a721:	test   %esi,%esi
  40a723:	jne    40a72d <mdf_bset_db_magic_update+0x7cd>
  40a725:	movl   $0x1,0x18(%r14)
  40a72d:	mov    0x35d8(%r14),%edx
  40a734:	test   %edx,%edx
  40a736:	je     40a978 <mdf_bset_db_magic_update+0xa18>
  40a73c:	mov    0xc(%rsp),%edx
  40a740:	cmp    %edx,%r13d
  40a743:	jae    40a9d4 <mdf_bset_db_magic_update+0xa74>
  40a749:	mov    0x18(%r14),%edi
  40a74d:	test   %edi,%edi
  40a74f:	je     40a978 <mdf_bset_db_magic_update+0xa18>
  40a755:	mov    %r13d,%r11d
  40a758:	sub    %r13d,%edx
  40a75b:	xor    %ebx,%ebx
  40a75d:	mov    0xa8(%r12,%r11,1),%ebp
  40a765:	cmp    %ebp,%edx
  40a767:	jae    40a7bd <mdf_bset_db_magic_update+0x85d>
  40a769:	jmpq   40a9d4 <mdf_bset_db_magic_update+0xa74>
  40a76e:	xchg   %ax,%ax
  40a770:	mov    0x35e0(%r14),%r8
  40a777:	mov    %r8,(%rsp)
  40a77b:	mov    (%rsp),%rdi
  40a77f:	lea    (%r12,%r11,1),%rsi
  40a783:	mov    %r15d,%ecx
  40a786:	callq  409f60 <mdf_bset_db_magic_update>
  40a78b:	test   %eax,%eax
  40a78d:	je     40aa30 <mdf_bset_db_magic_update+0xad0>
  40a793:	add    %ebp,%r13d
  40a796:	add    $0x1,%ebx
  40a799:	cmp    %ebx,0x18(%r14)
  40a79d:	jbe    40a978 <mdf_bset_db_magic_update+0xa18>
  40a7a3:	mov    %r13d,%r11d
  40a7a6:	mov    0xc(%rsp),%edx
  40a7aa:	mov    0xa8(%r12,%r11,1),%ebp
  40a7b2:	sub    %r13d,%edx
  40a7b5:	cmp    %ebp,%edx
  40a7b7:	jb     40a9d4 <mdf_bset_db_magic_update+0xa74>
  40a7bd:	test   %ebx,%ebx
  40a7bf:	je     40a770 <mdf_bset_db_magic_update+0x810>
  40a7c1:	mov    (%rsp),%r10
  40a7c5:	mov    0x3618(%r10),%r9
  40a7cc:	mov    %r9,(%rsp)
  40a7d0:	jmp    40a77b <mdf_bset_db_magic_update+0x81b>
  40a7d2:	mov    0x3590(%r14),%rax
  40a7d9:	movzwl 0x1244(%rax),%r10d
  40a7e1:	add    %r10d,%r13d
  40a7e4:	add    $0x1,%esi
  40a7e7:	jne    40a8cc <mdf_bset_db_magic_update+0x96c>
  40a7ed:	mov    0x3590(%r14),%r9
  40a7f4:	movzwl 0x1244(%r9),%r8d
  40a7fc:	add    %r8d,%r13d
  40a7ff:	cmp    $0xffffffff,%esi
  40a802:	je     40a8e7 <mdf_bset_db_magic_update+0x987>
  40a808:	mov    0x1288(%r9),%r11
  40a80f:	movzwl 0x1244(%r11),%ecx
  40a817:	add    %ecx,%r13d
  40a81a:	cmp    $0xfffffffe,%esi
  40a81d:	je     40a902 <mdf_bset_db_magic_update+0x9a2>
  40a823:	mov    0x1288(%r11),%rdx
  40a82a:	movzwl 0x1244(%rdx),%edi
  40a831:	add    %edi,%r13d
  40a834:	cmp    $0xfffffffd,%esi
  40a837:	je     40a91c <mdf_bset_db_magic_update+0x9bc>
  40a83d:	mov    0x1288(%rdx),%rbp
  40a844:	movzwl 0x1244(%rbp),%eax
  40a84b:	add    %eax,%r13d
  40a84e:	cmp    $0xfffffffc,%esi
  40a851:	je     40a936 <mdf_bset_db_magic_update+0x9d6>
  40a857:	mov    0x1288(%rbp),%r10
  40a85e:	movzwl 0x1244(%r10),%r9d
  40a866:	add    %r9d,%r13d
  40a869:	cmp    $0xfffffffb,%esi
  40a86c:	je     40a951 <mdf_bset_db_magic_update+0x9f1>
  40a872:	mov    0x1288(%r10),%r8
  40a879:	movzwl 0x1244(%r8),%r11d
  40a881:	add    %r11d,%r13d
  40a884:	cmp    $0xfffffffa,%esi
  40a887:	je     40a96c <mdf_bset_db_magic_update+0xa0c>
  40a88d:	mov    0x1288(%r8),%rax
  40a894:	movzwl 0x1244(%rax),%ecx
  40a89b:	add    $0x7,%esi
  40a89e:	add    %ecx,%r13d
  40a8a1:	cmp    %ebx,%esi
  40a8a3:	je     40a709 <mdf_bset_db_magic_update+0x7a9>
  40a8a9:	test   %esi,%esi
  40a8ab:	je     40a7d2 <mdf_bset_db_magic_update+0x872>
  40a8b1:	mov    0x1288(%rax),%rax
  40a8b8:	movzwl 0x1244(%rax),%r10d
  40a8c0:	add    %r10d,%r13d
  40a8c3:	add    $0x1,%esi
  40a8c6:	je     40a7ed <mdf_bset_db_magic_update+0x88d>
  40a8cc:	mov    0x1288(%rax),%r9
  40a8d3:	movzwl 0x1244(%r9),%r8d
  40a8db:	add    %r8d,%r13d
  40a8de:	cmp    $0xffffffff,%esi
  40a8e1:	jne    40a808 <mdf_bset_db_magic_update+0x8a8>
  40a8e7:	mov    0x3590(%r14),%r11
  40a8ee:	movzwl 0x1244(%r11),%ecx
  40a8f6:	add    %ecx,%r13d
  40a8f9:	cmp    $0xfffffffe,%esi
  40a8fc:	jne    40a823 <mdf_bset_db_magic_update+0x8c3>
  40a902:	mov    0x3590(%r14),%rdx
  40a909:	movzwl 0x1244(%rdx),%edi
  40a910:	add    %edi,%r13d
  40a913:	cmp    $0xfffffffd,%esi
  40a916:	jne    40a83d <mdf_bset_db_magic_update+0x8dd>
  40a91c:	mov    0x3590(%r14),%rbp
  40a923:	movzwl 0x1244(%rbp),%eax
  40a92a:	add    %eax,%r13d
  40a92d:	cmp    $0xfffffffc,%esi
  40a930:	jne    40a857 <mdf_bset_db_magic_update+0x8f7>
  40a936:	mov    0x3590(%r14),%r10
  40a93d:	movzwl 0x1244(%r10),%r9d
  40a945:	add    %r9d,%r13d
  40a948:	cmp    $0xfffffffb,%esi
  40a94b:	jne    40a872 <mdf_bset_db_magic_update+0x912>
  40a951:	mov    0x3590(%r14),%r8
  40a958:	movzwl 0x1244(%r8),%r11d
  40a960:	add    %r11d,%r13d
  40a963:	cmp    $0xfffffffa,%esi
  40a966:	jne    40a88d <mdf_bset_db_magic_update+0x92d>
  40a96c:	mov    0x3590(%r14),%rax
  40a973:	jmpq   40a894 <mdf_bset_db_magic_update+0x934>
  40a978:	add    $0x28,%rsp
  40a97c:	mov    $0x1,%eax
  40a981:	pop    %rbx
  40a982:	pop    %rbp
  40a983:	pop    %r12
  40a985:	pop    %r13
  40a987:	pop    %r14
  40a989:	pop    %r15
  40a98b:	retq   
  40a98c:	mov    0x3590(%r14),%rax
  40a993:	jmpq   40a6f4 <mdf_bset_db_magic_update+0x794>
  40a998:	mov    0x3590(%r14),%rax
  40a99f:	jmpq   40a6d8 <mdf_bset_db_magic_update+0x778>
  40a9a4:	mov    0x3590(%r14),%rax
  40a9ab:	jmpq   40a6bc <mdf_bset_db_magic_update+0x75c>
  40a9b0:	mov    0x3590(%r14),%rax
  40a9b7:	jmpq   40a69f <mdf_bset_db_magic_update+0x73f>
  40a9bc:	mov    0x3590(%r14),%rax
  40a9c3:	jmpq   40a683 <mdf_bset_db_magic_update+0x723>
  40a9c8:	mov    0x3590(%r14),%rax
  40a9cf:	jmpq   40a666 <mdf_bset_db_magic_update+0x706>
  40a9d4:	lea    0x223dc5(%rip),%rsi        # 62e7a0 <fil_path>
  40a9db:	lea    0x61c6(%rip),%rdi        # 410ba8 <__dso_handle+0xfe0>
  40a9e2:	xor    %eax,%eax
  40a9e4:	callq  405180 <aq_printf_inner@plt>
  40a9e9:	add    $0x28,%rsp
  40a9ed:	xor    %eax,%eax
  40a9ef:	pop    %rbx
  40a9f0:	pop    %rbp
  40a9f1:	pop    %r12
  40a9f3:	pop    %r13
  40a9f5:	pop    %r14
  40a9f7:	pop    %r15
  40a9f9:	retq   
  40a9fa:	lea    0x1c(%rsp),%rbp
  40a9ff:	mov    %r13d,%esi
  40aa02:	mov    %r14,%rdi
  40aa05:	add    %r12,%rsi
  40aa08:	mov    %rbp,%rdx
  40aa0b:	callq  409ee0 <mdf_bakset_huge_info_skip>
  40aa10:	add    0x1c(%rsp),%r13d
  40aa15:	mov    %rbp,%rdx
  40aa18:	mov    %r14,%rdi
  40aa1b:	mov    %r13d,%esi
  40aa1e:	add    %r12,%rsi
  40aa21:	callq  409f30 <mdf_bakset_mpp_ctl_skip>
  40aa26:	add    0x1c(%rsp),%r13d
  40aa2b:	jmpq   40a71d <mdf_bset_db_magic_update+0x7bd>
  40aa30:	lea    0x223d69(%rip),%rsi        # 62e7a0 <fil_path>
  40aa37:	lea    0x618a(%rip),%rdi        # 410bc8 <__dso_handle+0x1000>
  40aa3e:	callq  405180 <aq_printf_inner@plt>
  40aa43:	add    $0x28,%rsp
  40aa47:	xor    %eax,%eax
  40aa49:	pop    %rbx
  40aa4a:	pop    %rbp
  40aa4b:	pop    %r12
  40aa4d:	pop    %r13
  40aa4f:	pop    %r14
  40aa51:	pop    %r15
  40aa53:	retq   
  40aa54:	xchg   %ax,%ax
  40aa56:	nopw   %cs:0x0(%rax,%rax,1)

000000000040aa60 <mdf_bkp_check_low>:
  40aa60:	push   %r12
  40aa62:	push   %rbp
  40aa63:	mov    %rdi,%rbp
  40aa66:	push   %rbx
  40aa67:	mov    %rsi,%rbx
  40aa6a:	sub    $0x460,%rsp
  40aa71:	movzwl (%rsi),%edx
  40aa74:	movzwl 0x2(%rsi),%r12d
  40aa79:	lea    0x541e(%rip),%rsi        # 40fe9e <__dso_handle+0x2d6>
  40aa80:	mov    %rsp,%rdi
  40aa83:	movb   $0x0,0x2(%rsp)
  40aa88:	mov    %dx,(%rsp)
  40aa8c:	callq  4050f0 <strcasecmp@plt>
  40aa91:	xor    %r8d,%r8d
  40aa94:	test   %eax,%eax
  40aa96:	jne    40aaa0 <mdf_bkp_check_low+0x40>
  40aa98:	cmp    $0x4009,%r12w
  40aa9e:	ja     40aab0 <mdf_bkp_check_low+0x50>
  40aaa0:	add    $0x460,%rsp
  40aaa7:	mov    %r8d,%eax
  40aaaa:	pop    %rbx
  40aaab:	pop    %rbp
  40aaac:	pop    %r12
  40aaae:	retq   
  40aaaf:	nop
  40aab0:	lea    0x10(%rsp),%rdx
  40aab5:	mov    0x0(%rbp),%rsi
  40aab9:	xor    %eax,%eax
  40aabb:	mov    $0x89,%ecx
  40aac0:	mov    %rdx,%rdi
  40aac3:	rep stos %rax,%es:(%rdi)
  40aac6:	mov    %rsi,0x10(%rsp)
  40aacb:	movzwl 0x41c(%rbp),%esi
  40aad2:	mov    %rbx,%rdi
  40aad5:	callq  404f20 <bbkp_decode_piece_header@plt>
  40aada:	add    $0x460,%rsp
  40aae1:	mov    %eax,%r8d
  40aae4:	pop    %rbx
  40aae5:	not    %r8d
  40aae8:	shr    $0x1f,%r8d
  40aaec:	pop    %rbp
  40aaed:	mov    %r8d,%eax
  40aaf0:	pop    %r12
  40aaf2:	retq   
  40aaf3:	nopl   (%rax)
  40aaf6:	nopw   %cs:0x0(%rax,%rax,1)

000000000040ab00 <mdf_bkp_check>:
  40ab00:	push   %r13
  40ab02:	lea    0x2c00(%rdi),%rdx
  40ab09:	lea    0x57b6(%rip),%rcx        # 4102c6 <__dso_handle+0x6fe>
  40ab10:	xor    %eax,%eax
  40ab12:	push   %r12
  40ab14:	mov    %rsi,%r12
  40ab17:	push   %rbp
  40ab18:	lea    0x1a(%rsi),%rbp
  40ab1c:	lea    0x561b(%rip),%rsi        # 41013e <__dso_handle+0x576>
  40ab23:	push   %rbx
  40ab24:	mov    %rbp,%r8
  40ab27:	sub    $0x1118,%rsp
  40ab2e:	mov    %rsp,%rdi
  40ab31:	callq  404d40 <sprintf@plt>
  40ab36:	mov    %rsp,%rdi
  40ab39:	callq  404ef0 <os_file_open_normal@plt>
  40ab3e:	cmp    $0xffffffff,%eax
  40ab41:	mov    %eax,%ebx
  40ab43:	je     40abc0 <mdf_bkp_check+0xc0>
  40ab45:	lea    0x110(%rsp),%r13
  40ab4d:	xor    %esi,%esi
  40ab4f:	mov    $0x1000,%ecx
  40ab54:	mov    %eax,%edi
  40ab56:	mov    %r13,%rdx
  40ab59:	callq  404f10 <os_file_read_by_offset_normal@plt>
  40ab5e:	test   %eax,%eax
  40ab60:	je     40ab90 <mdf_bkp_check+0x90>
  40ab62:	mov    %r13,%rsi
  40ab65:	mov    %r12,%rdi
  40ab68:	callq  40aa60 <mdf_bkp_check_low>
  40ab6d:	test   %eax,%eax
  40ab6f:	je     40abe8 <mdf_bkp_check+0xe8>
  40ab71:	mov    %ebx,%edi
  40ab73:	callq  405120 <os_file_close@plt>
  40ab78:	add    $0x1118,%rsp
  40ab7f:	mov    $0x1,%eax
  40ab84:	pop    %rbx
  40ab85:	pop    %rbp
  40ab86:	pop    %r12
  40ab88:	pop    %r13
  40ab8a:	retq   
  40ab8b:	nopl   0x0(%rax,%rax,1)
  40ab90:	lea    0x6061(%rip),%rdi        # 410bf8 <__dso_handle+0x1030>
  40ab97:	mov    %rbp,%rsi
  40ab9a:	callq  405180 <aq_printf_inner@plt>
  40ab9f:	mov    %ebx,%edi
  40aba1:	callq  405120 <os_file_close@plt>
  40aba6:	add    $0x1118,%rsp
  40abad:	xor    %eax,%eax
  40abaf:	pop    %rbx
  40abb0:	pop    %rbp
  40abb1:	pop    %r12
  40abb3:	pop    %r13
  40abb5:	retq   
  40abb6:	nopw   %cs:0x0(%rax,%rax,1)
  40abc0:	lea    0x557e(%rip),%rdi        # 410145 <__dso_handle+0x57d>
  40abc7:	mov    %rbp,%rsi
  40abca:	xor    %eax,%eax
  40abcc:	callq  405180 <aq_printf_inner@plt>
  40abd1:	add    $0x1118,%rsp
  40abd8:	xor    %eax,%eax
  40abda:	pop    %rbx
  40abdb:	pop    %rbp
  40abdc:	pop    %r12
  40abde:	pop    %r13
  40abe0:	retq   
  40abe1:	nopl   0x0(%rax)
  40abe8:	lea    0x6031(%rip),%rdi        # 410c20 <__dso_handle+0x1058>
  40abef:	mov    %rbp,%rsi
  40abf2:	callq  405180 <aq_printf_inner@plt>
  40abf7:	mov    %ebx,%edi
  40abf9:	callq  405120 <os_file_close@plt>
  40abfe:	add    $0x1118,%rsp
  40ac05:	xor    %eax,%eax
  40ac07:	pop    %rbx
  40ac08:	pop    %rbp
  40ac09:	pop    %r12
  40ac0b:	pop    %r13
  40ac0d:	retq   
  40ac0e:	xchg   %ax,%ax

000000000040ac10 <show_bset_info>:
  40ac10:	push   %rbx
  40ac11:	mov    %rdi,%rbx
  40ac14:	lea    0x5a35(%rip),%rdi        # 410650 <__dso_handle+0xa88>
  40ac1b:	xor    %eax,%eax
  40ac1d:	callq  405180 <aq_printf_inner@plt>
  40ac22:	movsbl 0x1(%rbx),%edx
  40ac26:	movsbl (%rbx),%esi
  40ac29:	lea    0x5531(%rip),%rdi        # 410161 <__dso_handle+0x599>
  40ac30:	xor    %eax,%eax
  40ac32:	callq  405180 <aq_printf_inner@plt>
  40ac37:	mov    0x134(%rbx),%esi
  40ac3d:	lea    0x525d(%rip),%rdi        # 40fea1 <__dso_handle+0x2d9>
  40ac44:	xor    %eax,%eax
  40ac46:	callq  405180 <aq_printf_inner@plt>
  40ac4b:	mov    0x94c(%rbx),%esi
  40ac51:	lea    0x525a(%rip),%rdi        # 40feb2 <__dso_handle+0x2ea>
  40ac58:	xor    %eax,%eax
  40ac5a:	callq  405180 <aq_printf_inner@plt>
  40ac5f:	mov    0x16bc(%rbx),%esi
  40ac65:	lea    0x5253(%rip),%rdi        # 40febf <__dso_handle+0x2f7>
  40ac6c:	xor    %eax,%eax
  40ac6e:	callq  405180 <aq_printf_inner@plt>
  40ac73:	mov    0xdf8(%rbx),%esi
  40ac79:	lea    0x524d(%rip),%rdi        # 40fecd <__dso_handle+0x305>
  40ac80:	xor    %eax,%eax
  40ac82:	callq  405180 <aq_printf_inner@plt>
  40ac87:	mov    0x1ec4(%rbx),%esi
  40ac8d:	lea    0x5247(%rip),%rdi        # 40fedb <__dso_handle+0x313>
  40ac94:	xor    %eax,%eax
  40ac96:	callq  405180 <aq_printf_inner@plt>
  40ac9b:	mov    0x1ec8(%rbx),%esi
  40aca1:	lea    0x524a(%rip),%rdi        # 40fef2 <__dso_handle+0x32a>
  40aca8:	xor    %eax,%eax
  40acaa:	callq  405180 <aq_printf_inner@plt>
  40acaf:	mov    0x1ecc(%rbx),%esi
  40acb5:	lea    0x524b(%rip),%rdi        # 40ff07 <__dso_handle+0x33f>
  40acbc:	xor    %eax,%eax
  40acbe:	callq  405180 <aq_printf_inner@plt>
  40acc3:	mov    0x350c(%rbx),%esi
  40acc9:	lea    0x524a(%rip),%rdi        # 40ff1a <__dso_handle+0x352>
  40acd0:	xor    %eax,%eax
  40acd2:	callq  405180 <aq_printf_inner@plt>
  40acd7:	mov    0x3510(%rbx),%esi
  40acdd:	lea    0x524a(%rip),%rdi        # 40ff2e <__dso_handle+0x366>
  40ace4:	xor    %eax,%eax
  40ace6:	callq  405180 <aq_printf_inner@plt>
  40aceb:	mov    0x13c(%rbx),%esi
  40acf1:	lea    0x524a(%rip),%rdi        # 40ff42 <__dso_handle+0x37a>
  40acf8:	xor    %eax,%eax
  40acfa:	callq  405180 <aq_printf_inner@plt>
  40acff:	mov    0x140(%rbx),%esi
  40ad05:	lea    0x5245(%rip),%rdi        # 40ff51 <__dso_handle+0x389>
  40ad0c:	xor    %eax,%eax
  40ad0e:	callq  405180 <aq_printf_inner@plt>
  40ad13:	mov    0x18(%rbx),%esi
  40ad16:	lea    0x5452(%rip),%rdi        # 41016f <__dso_handle+0x5a7>
  40ad1d:	xor    %eax,%eax
  40ad1f:	callq  405180 <aq_printf_inner@plt>
  40ad24:	movzbl 0x2bf8(%rbx),%esi
  40ad2b:	lea    0x5453(%rip),%rdi        # 410185 <__dso_handle+0x5bd>
  40ad32:	xor    %eax,%eax
  40ad34:	callq  405180 <aq_printf_inner@plt>
  40ad39:	pop    %rbx
  40ad3a:	lea    0x590f(%rip),%rdi        # 410650 <__dso_handle+0xa88>
  40ad41:	xor    %eax,%eax
  40ad43:	jmpq   405180 <aq_printf_inner@plt>
  40ad48:	nopl   0x0(%rax,%rax,1)

000000000040ad50 <bset_process>:
  40ad50:	push   %r15
  40ad52:	push   %r14
  40ad54:	push   %r13
  40ad56:	push   %r12
  40ad58:	mov    %rdi,%r12
  40ad5b:	push   %rbp
  40ad5c:	push   %rbx
  40ad5d:	sub    $0x238,%rsp
  40ad64:	lea    0x223c15(%rip),%rax        # 62e980 <bufx>
  40ad6b:	lea    0x221b16(%rip),%r14        # 62c888 <buf>
  40ad72:	lea    0x223a27(%rip),%rdi        # 62e7a0 <fil_path>
  40ad79:	add    $0x1ff,%rax
  40ad7f:	and    $0xfffffffffffffe00,%rax
  40ad85:	mov    %rax,(%r14)
  40ad88:	callq  405548 <.plt.got+0x8>
  40ad8d:	test   %eax,%eax
  40ad8f:	je     40b382 <bset_process+0x632>
  40ad95:	xor    %eax,%eax
  40ad97:	callq  405460 <ucvt_init@plt>
  40ad9c:	lea    0x2239fd(%rip),%rdx        # 62e7a0 <fil_path>
  40ada3:	mov    (%rdx),%ecx
  40ada5:	add    $0x4,%rdx
  40ada9:	lea    -0x1010101(%rcx),%eax
  40adaf:	not    %ecx
  40adb1:	and    %ecx,%eax
  40adb3:	mov    %eax,%ebx
  40adb5:	and    $0x80808080,%ebx
  40adbb:	je     40ada3 <bset_process+0x53>
  40adbd:	mov    %ebx,%esi
  40adbf:	mov    %ebx,%edi
  40adc1:	lea    0x2(%rdx),%rbp
  40adc5:	shr    $0x10,%esi
  40adc8:	test   $0x8080,%eax
  40adcd:	lea    0x2239cc(%rip),%r9        # 62e7a0 <fil_path>
  40add4:	cmove  %esi,%edi
  40add7:	cmove  %rbp,%rdx
  40addb:	add    %dil,%dil
  40adde:	sbb    $0x3,%rdx
  40ade2:	sub    0x220167(%rip),%rdx        # 62af50 <fil_path@@Base-0x3850>
  40ade9:	lea    -0x1(%rdx),%r8d
  40aded:	cmpb   $0x2f,(%r9,%r8,1)
  40adf2:	je     40b36e <bset_process+0x61e>
  40adf8:	lea    0x120(%rsp),%r13
  40ae00:	lea    0x223999(%rip),%rdi        # 62e7a0 <fil_path>
  40ae07:	lea    0x53a8(%rip),%rsi        # 4101b6 <__dso_handle+0x5ee>
  40ae0e:	mov    %r13,%rdx
  40ae11:	callq  404fc0 <os_dir_get_first_file@plt>
  40ae16:	test   %rax,%rax
  40ae19:	je     40b408 <bset_process+0x6b8>
  40ae1f:	mov    %rax,%rdi
  40ae22:	callq  404da0 <os_dir_close@plt>
  40ae27:	lea    0x10(%rsp),%r15
  40ae2c:	lea    0x22396d(%rip),%rdx        # 62e7a0 <fil_path>
  40ae33:	lea    0x548c(%rip),%rcx        # 4102c6 <__dso_handle+0x6fe>
  40ae3a:	lea    0x52fd(%rip),%rsi        # 41013e <__dso_handle+0x576>
  40ae41:	mov    %r13,%r8
  40ae44:	xor    %eax,%eax
  40ae46:	mov    %r15,%rdi
  40ae49:	callq  404d40 <sprintf@plt>
  40ae4e:	mov    %r15,%rdi
  40ae51:	callq  404ef0 <os_file_open_normal@plt>
  40ae56:	lea    0x2205e7(%rip),%r10        # 62b444 <file>
  40ae5d:	cmp    $0xffffffff,%eax
  40ae60:	mov    %eax,%edi
  40ae62:	mov    %eax,(%r10)
  40ae65:	je     40b427 <bset_process+0x6d7>
  40ae6b:	mov    (%r14),%rdx
  40ae6e:	mov    $0x1,%ebx
  40ae73:	mov    $0x2000,%ebp
  40ae78:	jmp    40aeac <bset_process+0x15c>
  40ae7a:	nopw   0x0(%rax,%rax,1)
  40ae80:	mov    (%r14),%rdx
  40ae83:	mov    0xa8(%rdx),%ebp
  40ae89:	cmp    $0x2000,%ebp
  40ae8f:	jbe    40afb0 <bset_process+0x260>
  40ae95:	cmp    $0xfffff,%ebp
  40ae9b:	ja     40aee0 <bset_process+0x190>
  40ae9d:	test   %ebx,%ebx
  40ae9f:	je     40af1b <bset_process+0x1cb>
  40aea1:	lea    0x22059c(%rip),%rsi        # 62b444 <file>
  40aea8:	xor    %ebx,%ebx
  40aeaa:	mov    (%rsi),%edi
  40aeac:	xor    %esi,%esi
  40aeae:	mov    %ebp,%ecx
  40aeb0:	callq  405350 <os_file_read_by_offset@plt>
  40aeb5:	test   %eax,%eax
  40aeb7:	jne    40ae80 <bset_process+0x130>
  40aeb9:	lea    0x2238e0(%rip),%rsi        # 62e7a0 <fil_path>
  40aec0:	lea    0x50e2(%rip),%rdi        # 40ffa9 <__dso_handle+0x3e1>
  40aec7:	xor    %eax,%eax
  40aec9:	callq  405180 <aq_printf_inner@plt>
  40aece:	xor    %eax,%eax
  40aed0:	callq  406590 <db_mdf_exit>
  40aed5:	jmp    40ae80 <bset_process+0x130>
  40aed7:	nopw   0x0(%rax,%rax,1)
  40aee0:	lea    0x200(%rbp),%esi
  40aee6:	lea    0x5bb3(%rip),%rdx        # 410aa0 <__dso_handle+0xed8>
  40aeed:	mov    $0x5ff,%ecx
  40aef2:	mov    %r12,%rdi
  40aef5:	callq  404d90 <mem_malloc_ex@plt>
  40aefa:	test   %rax,%rax
  40aefd:	mov    %rax,%r13
  40af00:	je     40b3d4 <bset_process+0x684>
  40af06:	lea    0x1ff(%r13),%rdx
  40af0d:	and    $0xfffffffffffffe00,%rdx
  40af14:	test   %ebx,%ebx
  40af16:	mov    %rdx,(%r14)
  40af19:	jne    40aea1 <bset_process+0x151>
  40af1b:	lea    0x8(%rsp),%rsi
  40af20:	mov    %ebp,%ecx
  40af22:	mov    %r12,%rdi
  40af25:	callq  404d20 <bmeta_bakset_init_from_buf@plt>
  40af2a:	test   %eax,%eax
  40af2c:	js     40b3a1 <bset_process+0x651>
  40af32:	mov    0x8(%rsp),%rdx
  40af37:	lea    0x223862(%rip),%rsi        # 62e7a0 <fil_path>
  40af3e:	lea    0x2c00(%rdx),%rdi
  40af45:	callq  405040 <strcpy@plt>
  40af4a:	mov    0x8(%rsp),%rdi
  40af4f:	mov    0x3578(%rdi),%rbx
  40af56:	test   %rbx,%rbx
  40af59:	jne    40af71 <bset_process+0x221>
  40af5b:	jmp    40afd4 <bset_process+0x284>
  40af5d:	nopl   (%rax)
  40af60:	mov    0x440(%rbx),%rbx
  40af67:	mov    0x8(%rsp),%rdi
  40af6c:	test   %rbx,%rbx
  40af6f:	je     40afd4 <bset_process+0x284>
  40af71:	mov    %rbx,%rsi
  40af74:	callq  40ab00 <mdf_bkp_check>
  40af79:	test   %eax,%eax
  40af7b:	jne    40af60 <bset_process+0x210>
  40af7d:	lea    0x22381c(%rip),%rsi        # 62e7a0 <fil_path>
  40af84:	lea    0x1a(%rbx),%rdx
  40af88:	lea    0x5cb9(%rip),%rdi        # 410c48 <__dso_handle+0x1080>
  40af8f:	xor    %eax,%eax
  40af91:	callq  405180 <aq_printf_inner@plt>
  40af96:	mov    0x8(%rsp),%rsi
  40af9b:	mov    %r12,%rdi
  40af9e:	callq  404ea0 <bak2_bakset_deinit@plt>
  40afa3:	xor    %eax,%eax
  40afa5:	callq  406590 <db_mdf_exit>
  40afaa:	jmp    40af60 <bset_process+0x210>
  40afac:	nopl   0x0(%rax)
  40afb0:	lea    0x2237e9(%rip),%rsi        # 62e7a0 <fil_path>
  40afb7:	lea    0x514f(%rip),%rdi        # 41010d <__dso_handle+0x545>
  40afbe:	xor    %eax,%eax
  40afc0:	callq  405180 <aq_printf_inner@plt>
  40afc5:	xor    %eax,%eax
  40afc7:	callq  406590 <db_mdf_exit>
  40afcc:	mov    (%r14),%rdx
  40afcf:	jmpq   40ae9d <bset_process+0x14d>
  40afd4:	cmpl   $0x3,0x16bc(%rdi)
  40afdb:	je     40b452 <bset_process+0x702>
  40afe1:	callq  40ac10 <show_bset_info>
  40afe6:	lea    0x5b1b(%rip),%rdi        # 410b08 <__dso_handle+0xf40>
  40afed:	xor    %eax,%eax
  40afef:	callq  405180 <aq_printf_inner@plt>
  40aff4:	lea    0x5755(%rip),%rdi        # 410750 <__dso_handle+0xb88>
  40affb:	xor    %eax,%eax
  40affd:	callq  405180 <aq_printf_inner@plt>
  40b002:	mov    0x21ff3f(%rip),%r13        # 62af48 <stdin@GLIBC_2.2.5>
  40b009:	mov    0x0(%r13),%rdi
  40b00d:	callq  405160 <fflush@plt>
  40b012:	lea    0x2235a7(%rip),%rbx        # 62e5c0 <org_input>
  40b019:	mov    0x0(%r13),%rdx
  40b01d:	mov    $0x3,%esi
  40b022:	mov    %rbx,%rdi
  40b025:	mov    %rbx,%r15
  40b028:	callq  405320 <fgets@plt>
  40b02d:	cmpb   $0x20,(%rbx)
  40b030:	jne    40b042 <bset_process+0x2f2>
  40b032:	nopw   0x0(%rax,%rax,1)
  40b038:	add    $0x1,%r15
  40b03c:	cmpb   $0x20,(%r15)
  40b040:	je     40b038 <bset_process+0x2e8>
  40b042:	mov    %r15,%rdi
  40b045:	callq  404e50 <strlen@plt>
  40b04a:	test   %eax,%eax
  40b04c:	je     40b06c <bset_process+0x31c>
  40b04e:	mov    %eax,%r12d
  40b051:	lea    -0x1(%r15,%r12,1),%rcx
  40b056:	cmpb   $0x20,(%rcx)
  40b059:	jne    40b06c <bset_process+0x31c>
  40b05b:	nopl   0x0(%rax,%rax,1)
  40b060:	movb   $0x0,(%rcx)
  40b063:	sub    $0x1,%rcx
  40b067:	cmpb   $0x20,(%rcx)
  40b06a:	je     40b060 <bset_process+0x310>
  40b06c:	lea    0x22180d(%rip),%r12        # 62c880 <input>
  40b073:	nopl   0x0(%rax,%rax,1)
  40b078:	xor    %esi,%esi
  40b07a:	mov    $0xa,%edx
  40b07f:	mov    %r15,%rdi
  40b082:	mov    %r15,(%r12)
  40b086:	callq  405260 <strtol@plt>
  40b08b:	lea    0x323b3a(%rip),%rsi        # 72ebcc <value>
  40b092:	cmp    $0x2,%ax
  40b096:	mov    %ax,(%rsi)
  40b099:	je     40b13e <bset_process+0x3ee>
  40b09f:	mov    (%r12),%r8
  40b0a3:	movzbl (%r8),%r9d
  40b0a7:	and    $0xffffffdf,%r9d
  40b0ab:	cmp    $0x51,%r9b
  40b0af:	je     40b35c <bset_process+0x60c>
  40b0b5:	lea    0x4f02(%rip),%rdi        # 40ffbe <__dso_handle+0x3f6>
  40b0bc:	xor    %eax,%eax
  40b0be:	mov    %rbx,%r15
  40b0c1:	callq  405180 <aq_printf_inner@plt>
  40b0c6:	mov    0x0(%r13),%rdi
  40b0ca:	callq  405160 <fflush@plt>
  40b0cf:	mov    0x0(%r13),%rdx
  40b0d3:	mov    $0x3,%esi
  40b0d8:	mov    %rbx,%rdi
  40b0db:	callq  405320 <fgets@plt>
  40b0e0:	cmpb   $0x20,(%rbx)
  40b0e3:	jne    40b0f2 <bset_process+0x3a2>
  40b0e5:	nopl   (%rax)
  40b0e8:	add    $0x1,%r15
  40b0ec:	cmpb   $0x20,(%r15)
  40b0f0:	je     40b0e8 <bset_process+0x398>
  40b0f2:	mov    %r15,%rdi
  40b0f5:	callq  404e50 <strlen@plt>
  40b0fa:	test   %eax,%eax
  40b0fc:	je     40b078 <bset_process+0x328>
  40b102:	mov    %eax,%r10d
  40b105:	lea    -0x1(%r15,%r10,1),%r11
  40b10a:	cmpb   $0x20,(%r11)
  40b10e:	jne    40b078 <bset_process+0x328>
  40b114:	nopl   0x0(%rax)
  40b118:	movb   $0x0,(%r11)
  40b11c:	sub    $0x1,%r11
  40b120:	cmpb   $0x20,(%r11)
  40b124:	je     40b118 <bset_process+0x3c8>
  40b126:	jmpq   40b078 <bset_process+0x328>
  40b12b:	nopl   0x0(%rax,%rax,1)
  40b130:	lea    0x5681(%rip),%rdi        # 4107b8 <__dso_handle+0xbf0>
  40b137:	xor    %eax,%eax
  40b139:	callq  405180 <aq_printf_inner@plt>
  40b13e:	lea    0x4e94(%rip),%rdi        # 40ffd9 <__dso_handle+0x411>
  40b145:	xor    %eax,%eax
  40b147:	mov    %rbx,%r15
  40b14a:	callq  405180 <aq_printf_inner@plt>
  40b14f:	mov    0x0(%r13),%rdi
  40b153:	callq  405160 <fflush@plt>
  40b158:	mov    0x0(%r13),%rdx
  40b15c:	mov    $0x80,%esi
  40b161:	mov    %rbx,%rdi
  40b164:	callq  405320 <fgets@plt>
  40b169:	cmpb   $0x20,(%rbx)
  40b16c:	jne    40b17a <bset_process+0x42a>
  40b16e:	xchg   %ax,%ax
  40b170:	add    $0x1,%r15
  40b174:	cmpb   $0x20,(%r15)
  40b178:	je     40b170 <bset_process+0x420>
  40b17a:	mov    %r15,%rdi
  40b17d:	callq  404e50 <strlen@plt>
  40b182:	test   %eax,%eax
  40b184:	je     40b1a4 <bset_process+0x454>
  40b186:	mov    %eax,%eax
  40b188:	lea    -0x1(%r15,%rax,1),%rdi
  40b18d:	cmpb   $0x20,(%rdi)
  40b190:	jne    40b1a4 <bset_process+0x454>
  40b192:	nopw   0x0(%rax,%rax,1)
  40b198:	movb   $0x0,(%rdi)
  40b19b:	sub    $0x1,%rdi
  40b19f:	cmpb   $0x20,(%rdi)
  40b1a2:	je     40b198 <bset_process+0x448>
  40b1a4:	mov    %r15,%rdi
  40b1a7:	mov    %r15,(%r12)
  40b1ab:	callq  404e50 <strlen@plt>
  40b1b0:	xor    %edx,%edx
  40b1b2:	xor    %esi,%esi
  40b1b4:	mov    %r15,%rdi
  40b1b7:	movb   $0x0,-0x1(%r15,%rax,1)
  40b1bd:	callq  404dd0 <strtoul@plt>
  40b1c2:	lea    0x2235b7(%rip),%r8        # 62e780 <value32>
  40b1c9:	mov    (%r12),%rdi
  40b1cd:	xor    %esi,%esi
  40b1cf:	mov    $0xa,%edx
  40b1d4:	mov    %eax,(%r8)
  40b1d7:	callq  404d30 <strtoll@plt>
  40b1dc:	lea    0x3239e9(%rip),%r10        # 72ebcc <value>
  40b1e3:	lea    0x223056(%rip),%r9        # 62e240 <value64>
  40b1ea:	cmpw   $0x2,(%r10)
  40b1ef:	mov    %rax,(%r9)
  40b1f2:	jne    40b378 <bset_process+0x628>
  40b1f8:	mov    (%r12),%r11
  40b1fc:	cmpb   $0x2d,(%r11)
  40b200:	je     40b130 <bset_process+0x3e0>
  40b206:	lea    0x223573(%rip),%rdx        # 62e780 <value32>
  40b20d:	mov    (%rdx),%ecx
  40b20f:	lea    -0x1(%rcx),%esi
  40b212:	cmp    $0xfffffffd,%esi
  40b215:	ja     40b130 <bset_process+0x3e0>
  40b21b:	mov    (%r14),%rsi
  40b21e:	mov    0x8(%rsp),%rdi
  40b223:	mov    %ebp,%edx
  40b225:	callq  409f60 <mdf_bset_db_magic_update>
  40b22a:	test   %eax,%eax
  40b22c:	je     40b478 <bset_process+0x728>
  40b232:	lea    0x223547(%rip),%rcx        # 62e780 <value32>
  40b239:	mov    0x8(%rsp),%rdi
  40b23e:	mov    (%rcx),%r15d
  40b241:	mov    %r15d,0x134(%rdi)
  40b248:	callq  40ac10 <show_bset_info>
  40b24d:	lea    0x55dc(%rip),%rdi        # 410830 <__dso_handle+0xc68>
  40b254:	xor    %eax,%eax
  40b256:	callq  405180 <aq_printf_inner@plt>
  40b25b:	mov    0x0(%r13),%rdi
  40b25f:	callq  405160 <fflush@plt>
  40b264:	mov    0x0(%r13),%rdx
  40b268:	mov    $0x2,%esi
  40b26d:	mov    %rbx,%rdi
  40b270:	callq  405320 <fgets@plt>
  40b275:	cmpb   $0x20,(%rbx)
  40b278:	jne    40b289 <bset_process+0x539>
  40b27a:	nopw   0x0(%rax,%rax,1)
  40b280:	add    $0x1,%rbx
  40b284:	cmpb   $0x20,(%rbx)
  40b287:	je     40b280 <bset_process+0x530>
  40b289:	mov    %rbx,%rdi
  40b28c:	callq  404e50 <strlen@plt>
  40b291:	test   %eax,%eax
  40b293:	je     40b2b4 <bset_process+0x564>
  40b295:	mov    %eax,%r13d
  40b298:	lea    -0x1(%rbx,%r13,1),%rax
  40b29d:	cmpb   $0x20,(%rax)
  40b2a0:	jne    40b2b4 <bset_process+0x564>
  40b2a2:	nopw   0x0(%rax,%rax,1)
  40b2a8:	movb   $0x0,(%rax)
  40b2ab:	sub    $0x1,%rax
  40b2af:	cmpb   $0x20,(%rax)
  40b2b2:	je     40b2a8 <bset_process+0x558>
  40b2b4:	mov    %rbx,(%r12)
  40b2b8:	movzbl (%rbx),%ebx
  40b2bb:	and    $0xffffffdf,%ebx
  40b2be:	cmp    $0x59,%bl
  40b2c1:	jne    40b355 <bset_process+0x605>
  40b2c7:	mov    0x8(%rsp),%rdi
  40b2cc:	mov    0x3578(%rdi),%r12
  40b2d3:	test   %r12,%r12
  40b2d6:	jne    40b2f2 <bset_process+0x5a2>
  40b2d8:	jmp    40b329 <bset_process+0x5d9>
  40b2da:	nopw   0x0(%rax,%rax,1)
  40b2e0:	mov    0x440(%r12),%r12
  40b2e8:	test   %r12,%r12
  40b2eb:	je     40b329 <bset_process+0x5d9>
  40b2ed:	mov    0x8(%rsp),%rdi
  40b2f2:	mov    0x134(%rdi),%esi
  40b2f8:	mov    %r12,%rdi
  40b2fb:	callq  409a20 <mdf_bkp_db_magic_udpate>
  40b300:	test   %eax,%eax
  40b302:	jne    40b2e0 <bset_process+0x590>
  40b304:	lea    0x1a(%r12),%rsi
  40b309:	lea    0x59d0(%rip),%rdi        # 410ce0 <__dso_handle+0x1118>
  40b310:	callq  405180 <aq_printf_inner@plt>
  40b315:	xor    %eax,%eax
  40b317:	callq  406590 <db_mdf_exit>
  40b31c:	mov    0x440(%r12),%r12
  40b324:	test   %r12,%r12
  40b327:	jne    40b2ed <bset_process+0x59d>
  40b329:	mov    (%r14),%rdx
  40b32c:	lea    0x220111(%rip),%r14        # 62b444 <file>
  40b333:	xor    %esi,%esi
  40b335:	mov    %ebp,%ecx
  40b337:	mov    (%r14),%edi
  40b33a:	callq  404ee0 <os_file_write_by_offset@plt>
  40b33f:	test   %eax,%eax
  40b341:	jne    40b3ee <bset_process+0x69e>
  40b347:	lea    0x4cf1(%rip),%rdi        # 41003f <__dso_handle+0x477>
  40b34e:	xor    %eax,%eax
  40b350:	callq  405180 <aq_printf_inner@plt>
  40b355:	xor    %eax,%eax
  40b357:	callq  406590 <db_mdf_exit>
  40b35c:	add    $0x238,%rsp
  40b363:	pop    %rbx
  40b364:	pop    %rbp
  40b365:	pop    %r12
  40b367:	pop    %r13
  40b369:	pop    %r14
  40b36b:	pop    %r15
  40b36d:	retq   
  40b36e:	movb   $0x0,(%r9,%r8,1)
  40b373:	jmpq   40adf8 <bset_process+0xa8>
  40b378:	mov    0x8(%rsp),%rdi
  40b37d:	jmpq   40b248 <bset_process+0x4f8>
  40b382:	lea    0x223417(%rip),%rsi        # 62e7a0 <fil_path>
  40b389:	lea    0x4e0a(%rip),%rdi        # 41019a <__dso_handle+0x5d2>
  40b390:	callq  405180 <aq_printf_inner@plt>
  40b395:	xor    %eax,%eax
  40b397:	callq  406590 <db_mdf_exit>
  40b39c:	jmpq   40ad95 <bset_process+0x45>
  40b3a1:	mov    0x8(%rsp),%rsi
  40b3a6:	test   %rsi,%rsi
  40b3a9:	je     40b3b3 <bset_process+0x663>
  40b3ab:	mov    %r12,%rdi
  40b3ae:	callq  404ea0 <bak2_bakset_deinit@plt>
  40b3b3:	lea    0x2233e6(%rip),%rsi        # 62e7a0 <fil_path>
  40b3ba:	lea    0x4e15(%rip),%rdi        # 4101d6 <__dso_handle+0x60e>
  40b3c1:	xor    %eax,%eax
  40b3c3:	callq  405180 <aq_printf_inner@plt>
  40b3c8:	xor    %eax,%eax
  40b3ca:	callq  406590 <db_mdf_exit>
  40b3cf:	jmpq   40af32 <bset_process+0x1e2>
  40b3d4:	lea    0x4d4c(%rip),%rdi        # 410127 <__dso_handle+0x55f>
  40b3db:	xor    %eax,%eax
  40b3dd:	callq  405180 <aq_printf_inner@plt>
  40b3e2:	xor    %eax,%eax
  40b3e4:	callq  406590 <db_mdf_exit>
  40b3e9:	jmpq   40af06 <bset_process+0x1b6>
  40b3ee:	lea    0x4c5f(%rip),%rdi        # 410054 <__dso_handle+0x48c>
  40b3f5:	xor    %eax,%eax
  40b3f7:	callq  405180 <aq_printf_inner@plt>
  40b3fc:	xor    %eax,%eax
  40b3fe:	callq  406590 <db_mdf_exit>
  40b403:	jmpq   40b35c <bset_process+0x60c>
  40b408:	lea    0x223391(%rip),%rsi        # 62e7a0 <fil_path>
  40b40f:	lea    0x4d84(%rip),%rdi        # 41019a <__dso_handle+0x5d2>
  40b416:	callq  405180 <aq_printf_inner@plt>
  40b41b:	xor    %eax,%eax
  40b41d:	callq  406590 <db_mdf_exit>
  40b422:	jmpq   40ae27 <bset_process+0xd7>
  40b427:	lea    0x223372(%rip),%rsi        # 62e7a0 <fil_path>
  40b42e:	lea    0x4d87(%rip),%rdi        # 4101bc <__dso_handle+0x5f4>
  40b435:	xor    %eax,%eax
  40b437:	callq  405180 <aq_printf_inner@plt>
  40b43c:	xor    %eax,%eax
  40b43e:	callq  406590 <db_mdf_exit>
  40b443:	lea    0x21fffa(%rip),%r11        # 62b444 <file>
  40b44a:	mov    (%r11),%edi
  40b44d:	jmpq   40ae6b <bset_process+0x11b>
  40b452:	lea    0x223347(%rip),%rsi        # 62e7a0 <fil_path>
  40b459:	lea    0x5820(%rip),%rdi        # 410c80 <__dso_handle+0x10b8>
  40b460:	xor    %eax,%eax
  40b462:	callq  405180 <aq_printf_inner@plt>
  40b467:	xor    %eax,%eax
  40b469:	callq  406590 <db_mdf_exit>
  40b46e:	mov    0x8(%rsp),%rdi
  40b473:	jmpq   40afe1 <bset_process+0x291>
  40b478:	lea    0x223321(%rip),%rsi        # 62e7a0 <fil_path>
  40b47f:	lea    0x5832(%rip),%rdi        # 410cb8 <__dso_handle+0x10f0>
  40b486:	xor    %eax,%eax
  40b488:	callq  405180 <aq_printf_inner@plt>
  40b48d:	jmpq   40b355 <bset_process+0x605>
  40b492:	nopl   0x0(%rax)
  40b496:	nopw   %cs:0x0(%rax,%rax,1)

000000000040b4a0 <show_dbf_info>:
  40b4a0:	lea    0x51a9(%rip),%rdi        # 410650 <__dso_handle+0xa88>
  40b4a7:	sub    $0x8,%rsp
  40b4ab:	xor    %eax,%eax
  40b4ad:	callq  405180 <aq_printf_inner@plt>
  40b4b2:	lea    0x323727(%rip),%rax        # 72ebe0 <db_magic>
  40b4b9:	lea    0x4d34(%rip),%rdi        # 4101f4 <__dso_handle+0x62c>
  40b4c0:	mov    (%rax),%esi
  40b4c2:	xor    %eax,%eax
  40b4c4:	callq  405180 <aq_printf_inner@plt>
  40b4c9:	lea    0x3236e8(%rip),%rdx        # 72ebb8 <next_trxid>
  40b4d0:	lea    0x4d2c(%rip),%rdi        # 410203 <__dso_handle+0x63b>
  40b4d7:	xor    %eax,%eax
  40b4d9:	mov    (%rdx),%rsi
  40b4dc:	callq  405180 <aq_printf_inner@plt>
  40b4e1:	lea    0x223288(%rip),%rcx        # 62e770 <pemnt_magic>
  40b4e8:	lea    0x4d27(%rip),%rdi        # 410216 <__dso_handle+0x64e>
  40b4ef:	xor    %eax,%eax
  40b4f1:	mov    (%rcx),%esi
  40b4f3:	callq  405180 <aq_printf_inner@plt>
  40b4f8:	lea    0x2230a9(%rip),%rsi        # 62e5a8 <enable_page_check>
  40b4ff:	lea    0x4d22(%rip),%rdi        # 410228 <__dso_handle+0x660>
  40b506:	xor    %eax,%eax
  40b508:	movzbl (%rsi),%esi
  40b50b:	callq  405180 <aq_printf_inner@plt>
  40b510:	lea    0x5139(%rip),%rdi        # 410650 <__dso_handle+0xa88>
  40b517:	xor    %eax,%eax
  40b519:	add    $0x8,%rsp
  40b51d:	jmpq   405180 <aq_printf_inner@plt>
  40b522:	nopl   0x0(%rax)
  40b526:	nopw   %cs:0x0(%rax,%rax,1)

000000000040b530 <dbf_process_for_bp>:
  40b530:	push   %r15
  40b532:	push   %r14
  40b534:	push   %r13
  40b536:	push   %r12
  40b538:	push   %rbp
  40b539:	push   %rbx
  40b53a:	sub    $0x18,%rsp
  40b53e:	lea    0x22343b(%rip),%rax        # 62e980 <bufx>
  40b545:	lea    0x223254(%rip),%r14        # 62e7a0 <fil_path>
  40b54c:	lea    0x221335(%rip),%r13        # 62c888 <buf>
  40b553:	add    $0x1ff,%rax
  40b559:	mov    %r14,%rdi
  40b55c:	and    $0xfffffffffffffe00,%rax
  40b562:	mov    %rax,0x0(%r13)
  40b566:	callq  405540 <.plt.got>
  40b56b:	test   %eax,%eax
  40b56d:	je     40ba04 <dbf_process_for_bp+0x4d4>
  40b573:	mov    %r14,%rdi
  40b576:	callq  404ef0 <os_file_open_normal@plt>
  40b57b:	lea    0x21fec2(%rip),%rcx        # 62b444 <file>
  40b582:	cmp    $0xffffffff,%eax
  40b585:	mov    %eax,%edi
  40b587:	mov    %eax,(%rcx)
  40b589:	je     40ba30 <dbf_process_for_bp+0x500>
  40b58f:	mov    0x0(%r13),%rdx
  40b593:	xor    %esi,%esi
  40b595:	mov    $0x100000,%ecx
  40b59a:	callq  405350 <os_file_read_by_offset@plt>
  40b59f:	test   %eax,%eax
  40b5a1:	je     40b9e9 <dbf_process_for_bp+0x4b9>
  40b5a7:	mov    0x21f99a(%rip),%rbp        # 62af48 <stdin@GLIBC_2.2.5>
  40b5ae:	lea    0x22300b(%rip),%rbx        # 62e5c0 <org_input>
  40b5b5:	lea    0x2212c4(%rip),%r12        # 62c880 <input>
  40b5bc:	nopl   0x0(%rax)
  40b5c0:	lea    0x5741(%rip),%rdi        # 410d08 <__dso_handle+0x1140>
  40b5c7:	xor    %eax,%eax
  40b5c9:	mov    %rbx,%r15
  40b5cc:	callq  405180 <aq_printf_inner@plt>
  40b5d1:	mov    0x0(%rbp),%rdi
  40b5d5:	callq  405160 <fflush@plt>
  40b5da:	mov    0x0(%rbp),%rdx
  40b5de:	mov    $0x80,%esi
  40b5e3:	mov    %rbx,%rdi
  40b5e6:	callq  405320 <fgets@plt>
  40b5eb:	cmpb   $0x20,(%rbx)
  40b5ee:	jne    40b5fa <dbf_process_for_bp+0xca>
  40b5f0:	add    $0x1,%r15
  40b5f4:	cmpb   $0x20,(%r15)
  40b5f8:	je     40b5f0 <dbf_process_for_bp+0xc0>
  40b5fa:	mov    %r15,%rdi
  40b5fd:	callq  404e50 <strlen@plt>
  40b602:	test   %eax,%eax
  40b604:	je     40b624 <dbf_process_for_bp+0xf4>
  40b606:	mov    %eax,%esi
  40b608:	lea    -0x1(%r15,%rsi,1),%rdi
  40b60d:	cmpb   $0x20,(%rdi)
  40b610:	jne    40b624 <dbf_process_for_bp+0xf4>
  40b612:	nopw   0x0(%rax,%rax,1)
  40b618:	movb   $0x0,(%rdi)
  40b61b:	sub    $0x1,%rdi
  40b61f:	cmpb   $0x20,(%rdi)
  40b622:	je     40b618 <dbf_process_for_bp+0xe8>
  40b624:	movzbl (%r15),%r8d
  40b628:	mov    %r15,(%r12)
  40b62c:	and    $0xffffffdf,%r8d
  40b630:	cmp    $0x51,%r8b
  40b634:	je     40b66c <dbf_process_for_bp+0x13c>
  40b636:	xor    %esi,%esi
  40b638:	mov    $0xa,%edx
  40b63d:	mov    %r15,%rdi
  40b640:	callq  405260 <strtol@plt>
  40b645:	lea    0x223128(%rip),%r9        # 62e774 <page_size>
  40b64c:	test   $0xfff,%eax
  40b651:	mov    %eax,%r10d
  40b654:	mov    %eax,(%r9)
  40b657:	je     40b67b <dbf_process_for_bp+0x14b>
  40b659:	lea    0x4be0(%rip),%rdi        # 410240 <__dso_handle+0x678>
  40b660:	xor    %eax,%eax
  40b662:	callq  405180 <aq_printf_inner@plt>
  40b667:	jmpq   40b5c0 <dbf_process_for_bp+0x90>
  40b66c:	add    $0x18,%rsp
  40b670:	pop    %rbx
  40b671:	pop    %rbp
  40b672:	pop    %r12
  40b674:	pop    %r13
  40b676:	pop    %r14
  40b678:	pop    %r15
  40b67a:	retq   
  40b67b:	shl    $0x2,%r10d
  40b67f:	add    0x0(%r13),%r10
  40b683:	cmpb   $0x64,0x14(%r10)
  40b688:	je     40b6ac <dbf_process_for_bp+0x17c>
  40b68a:	lea    0x569f(%rip),%rdi        # 410d30 <__dso_handle+0x1168>
  40b691:	mov    %r14,%rsi
  40b694:	xor    %eax,%eax
  40b696:	mov    %r10,0x8(%rsp)
  40b69b:	callq  405180 <aq_printf_inner@plt>
  40b6a0:	xor    %eax,%eax
  40b6a2:	callq  406590 <db_mdf_exit>
  40b6a7:	mov    0x8(%rsp),%r10
  40b6ac:	mov    0x3d1(%r10),%eax
  40b6b3:	lea    0x2230b6(%rip),%r14        # 62e770 <pemnt_magic>
  40b6ba:	lea    0x4f8f(%rip),%rdi        # 410650 <__dso_handle+0xa88>
  40b6c1:	mov    0x2f(%r10),%r11d
  40b6c5:	lea    0x323514(%rip),%r15        # 72ebe0 <db_magic>
  40b6cc:	mov    %eax,(%r14)
  40b6cf:	xor    %eax,%eax
  40b6d1:	mov    %r11d,(%r15)
  40b6d4:	callq  405180 <aq_printf_inner@plt>
  40b6d9:	mov    (%r15),%esi
  40b6dc:	lea    0x4b11(%rip),%rdi        # 4101f4 <__dso_handle+0x62c>
  40b6e3:	xor    %eax,%eax
  40b6e5:	callq  405180 <aq_printf_inner@plt>
  40b6ea:	lea    0x22307f(%rip),%rcx        # 62e770 <pemnt_magic>
  40b6f1:	lea    0x4b5a(%rip),%rdi        # 410252 <__dso_handle+0x68a>
  40b6f8:	xor    %eax,%eax
  40b6fa:	mov    (%rcx),%esi
  40b6fc:	callq  405180 <aq_printf_inner@plt>
  40b701:	lea    0x4f48(%rip),%rdi        # 410650 <__dso_handle+0xa88>
  40b708:	xor    %eax,%eax
  40b70a:	callq  405180 <aq_printf_inner@plt>
  40b70f:	nop
  40b710:	lea    0x5649(%rip),%rdi        # 410d60 <__dso_handle+0x1198>
  40b717:	xor    %eax,%eax
  40b719:	mov    %rbx,%r14
  40b71c:	callq  405180 <aq_printf_inner@plt>
  40b721:	mov    0x0(%rbp),%rdi
  40b725:	callq  405160 <fflush@plt>
  40b72a:	mov    0x0(%rbp),%rdx
  40b72e:	mov    $0x80,%esi
  40b733:	mov    %rbx,%rdi
  40b736:	callq  405320 <fgets@plt>
  40b73b:	cmpb   $0x20,(%rbx)
  40b73e:	jne    40b74a <dbf_process_for_bp+0x21a>
  40b740:	add    $0x1,%r14
  40b744:	cmpb   $0x20,(%r14)
  40b748:	je     40b740 <dbf_process_for_bp+0x210>
  40b74a:	mov    %r14,%rdi
  40b74d:	callq  404e50 <strlen@plt>
  40b752:	test   %eax,%eax
  40b754:	je     40b774 <dbf_process_for_bp+0x244>
  40b756:	mov    %eax,%edx
  40b758:	lea    -0x1(%r14,%rdx,1),%rsi
  40b75d:	cmpb   $0x20,(%rsi)
  40b760:	jne    40b774 <dbf_process_for_bp+0x244>
  40b762:	nopw   0x0(%rax,%rax,1)
  40b768:	movb   $0x0,(%rsi)
  40b76b:	sub    $0x1,%rsi
  40b76f:	cmpb   $0x20,(%rsi)
  40b772:	je     40b768 <dbf_process_for_bp+0x238>
  40b774:	movzbl (%r14),%edi
  40b778:	mov    %r14,(%r12)
  40b77c:	and    $0xffffffdf,%edi
  40b77f:	cmp    $0x51,%dil
  40b783:	je     40b66c <dbf_process_for_bp+0x13c>
  40b789:	xor    %esi,%esi
  40b78b:	mov    $0xa,%edx
  40b790:	mov    %r14,%rdi
  40b793:	callq  405260 <strtol@plt>
  40b798:	lea    0x32342d(%rip),%r8        # 72ebcc <value>
  40b79f:	mov    %ax,(%r8)
  40b7a3:	sub    $0x1,%eax
  40b7a6:	cmp    $0x1,%ax
  40b7aa:	jbe    40b7bf <dbf_process_for_bp+0x28f>
  40b7ac:	lea    0x4ab1(%rip),%rdi        # 410264 <__dso_handle+0x69c>
  40b7b3:	xor    %eax,%eax
  40b7b5:	callq  405180 <aq_printf_inner@plt>
  40b7ba:	jmpq   40b710 <dbf_process_for_bp+0x1e0>
  40b7bf:	lea    0x4aac(%rip),%rdi        # 410272 <__dso_handle+0x6aa>
  40b7c6:	xor    %eax,%eax
  40b7c8:	mov    %rbx,%r14
  40b7cb:	callq  405180 <aq_printf_inner@plt>
  40b7d0:	mov    0x0(%rbp),%rdi
  40b7d4:	callq  405160 <fflush@plt>
  40b7d9:	mov    0x0(%rbp),%rdx
  40b7dd:	mov    $0x80,%esi
  40b7e2:	mov    %rbx,%rdi
  40b7e5:	callq  405320 <fgets@plt>
  40b7ea:	cmpb   $0x20,(%rbx)
  40b7ed:	jne    40b7fa <dbf_process_for_bp+0x2ca>
  40b7ef:	nop
  40b7f0:	add    $0x1,%r14
  40b7f4:	cmpb   $0x20,(%r14)
  40b7f8:	je     40b7f0 <dbf_process_for_bp+0x2c0>
  40b7fa:	mov    %r14,%rdi
  40b7fd:	callq  404e50 <strlen@plt>
  40b802:	test   %eax,%eax
  40b804:	je     40b826 <dbf_process_for_bp+0x2f6>
  40b806:	mov    %eax,%r9d
  40b809:	lea    -0x1(%r14,%r9,1),%r10
  40b80e:	cmpb   $0x20,(%r10)
  40b812:	jne    40b826 <dbf_process_for_bp+0x2f6>
  40b814:	nopl   0x0(%rax)
  40b818:	movb   $0x0,(%r10)
  40b81c:	sub    $0x1,%r10
  40b820:	cmpb   $0x20,(%r10)
  40b824:	je     40b818 <dbf_process_for_bp+0x2e8>
  40b826:	mov    %r14,%rdi
  40b829:	mov    %r14,(%r12)
  40b82d:	callq  404e50 <strlen@plt>
  40b832:	lea    0x323393(%rip),%r11        # 72ebcc <value>
  40b839:	sub    $0x1,%eax
  40b83c:	movb   $0x0,(%r14,%rax,1)
  40b841:	movzwl (%r11),%eax
  40b845:	cmp    $0x1,%ax
  40b849:	je     40b9b3 <dbf_process_for_bp+0x483>
  40b84f:	cmp    $0x2,%ax
  40b853:	je     40b983 <dbf_process_for_bp+0x453>
  40b859:	lea    0x222f10(%rip),%rcx        # 62e770 <pemnt_magic>
  40b860:	mov    (%r15),%edi
  40b863:	mov    (%rcx),%esi
  40b865:	lea    0x222f08(%rip),%r10        # 62e774 <page_size>
  40b86c:	mov    (%r10),%edx
  40b86f:	lea    0x0(,%rdx,4),%r11d
  40b877:	add    0x0(%r13),%r11
  40b87b:	movzbl 0x204(%r11),%eax
  40b883:	mov    %edi,0x2f(%r11)
  40b887:	mov    %esi,0x3d1(%r11)
  40b88e:	test   %al,%al
  40b890:	jne    40ba56 <dbf_process_for_bp+0x526>
  40b896:	lea    0x4db3(%rip),%rdi        # 410650 <__dso_handle+0xa88>
  40b89d:	xor    %eax,%eax
  40b89f:	callq  405180 <aq_printf_inner@plt>
  40b8a4:	mov    (%r15),%esi
  40b8a7:	lea    0x4946(%rip),%rdi        # 4101f4 <__dso_handle+0x62c>
  40b8ae:	xor    %eax,%eax
  40b8b0:	callq  405180 <aq_printf_inner@plt>
  40b8b5:	lea    0x222eb4(%rip),%r15        # 62e770 <pemnt_magic>
  40b8bc:	lea    0x498f(%rip),%rdi        # 410252 <__dso_handle+0x68a>
  40b8c3:	xor    %eax,%eax
  40b8c5:	mov    (%r15),%esi
  40b8c8:	callq  405180 <aq_printf_inner@plt>
  40b8cd:	lea    0x4d7c(%rip),%rdi        # 410650 <__dso_handle+0xa88>
  40b8d4:	xor    %eax,%eax
  40b8d6:	callq  405180 <aq_printf_inner@plt>
  40b8db:	lea    0x54ee(%rip),%rdi        # 410dd0 <__dso_handle+0x1208>
  40b8e2:	xor    %eax,%eax
  40b8e4:	callq  405180 <aq_printf_inner@plt>
  40b8e9:	mov    0x0(%rbp),%rdi
  40b8ed:	callq  405160 <fflush@plt>
  40b8f2:	mov    0x0(%rbp),%rdx
  40b8f6:	mov    $0x2,%esi
  40b8fb:	mov    %rbx,%rdi
  40b8fe:	callq  405320 <fgets@plt>
  40b903:	cmpb   $0x20,(%rbx)
  40b906:	jne    40b919 <dbf_process_for_bp+0x3e9>
  40b908:	nopl   0x0(%rax,%rax,1)
  40b910:	add    $0x1,%rbx
  40b914:	cmpb   $0x20,(%rbx)
  40b917:	je     40b910 <dbf_process_for_bp+0x3e0>
  40b919:	mov    %rbx,%rdi
  40b91c:	callq  404e50 <strlen@plt>
  40b921:	test   %eax,%eax
  40b923:	je     40b944 <dbf_process_for_bp+0x414>
  40b925:	mov    %eax,%ebp
  40b927:	lea    -0x1(%rbx,%rbp,1),%rcx
  40b92c:	cmpb   $0x20,(%rcx)
  40b92f:	jne    40b944 <dbf_process_for_bp+0x414>
  40b931:	nopl   0x0(%rax)
  40b938:	movb   $0x0,(%rcx)
  40b93b:	sub    $0x1,%rcx
  40b93f:	cmpb   $0x20,(%rcx)
  40b942:	je     40b938 <dbf_process_for_bp+0x408>
  40b944:	mov    %rbx,(%r12)
  40b948:	movzbl (%rbx),%ebx
  40b94b:	and    $0xffffffdf,%ebx
  40b94e:	cmp    $0x59,%bl
  40b951:	je     40ba73 <dbf_process_for_bp+0x543>
  40b957:	lea    0x21fae6(%rip),%r12        # 62b444 <file>
  40b95e:	mov    (%r12),%edi
  40b962:	callq  405130 <os_file_flush@plt>
  40b967:	lea    0x21fad6(%rip),%rsi        # 62b444 <file>
  40b96e:	mov    (%rsi),%edi
  40b970:	add    $0x18,%rsp
  40b974:	pop    %rbx
  40b975:	pop    %rbp
  40b976:	pop    %r12
  40b978:	pop    %r13
  40b97a:	pop    %r14
  40b97c:	pop    %r15
  40b97e:	jmpq   405120 <os_file_close@plt>
  40b983:	xor    %edx,%edx
  40b985:	xor    %esi,%esi
  40b987:	mov    %r14,%rdi
  40b98a:	callq  404dd0 <strtoul@plt>
  40b98f:	lea    0x222dda(%rip),%rdx        # 62e770 <pemnt_magic>
  40b996:	test   %eax,%eax
  40b998:	mov    %eax,(%rdx)
  40b99a:	jne    40bab6 <dbf_process_for_bp+0x586>
  40b9a0:	lea    0x5401(%rip),%rdi        # 410da8 <__dso_handle+0x11e0>
  40b9a7:	xor    %eax,%eax
  40b9a9:	callq  405180 <aq_printf_inner@plt>
  40b9ae:	jmpq   40b710 <dbf_process_for_bp+0x1e0>
  40b9b3:	xor    %edx,%edx
  40b9b5:	xor    %esi,%esi
  40b9b7:	mov    %r14,%rdi
  40b9ba:	callq  404dd0 <strtoul@plt>
  40b9bf:	mov    (%r12),%r8
  40b9c3:	mov    %eax,(%r15)
  40b9c6:	cmpb   $0x2d,(%r8)
  40b9ca:	je     40b9d6 <dbf_process_for_bp+0x4a6>
  40b9cc:	lea    -0x1(%rax),%r14d
  40b9d0:	cmp    $0xfffffffd,%r14d
  40b9d4:	jbe    40ba1f <dbf_process_for_bp+0x4ef>
  40b9d6:	lea    0x4ddb(%rip),%rdi        # 4107b8 <__dso_handle+0xbf0>
  40b9dd:	xor    %eax,%eax
  40b9df:	callq  405180 <aq_printf_inner@plt>
  40b9e4:	jmpq   40b710 <dbf_process_for_bp+0x1e0>
  40b9e9:	lea    0x45b9(%rip),%rdi        # 40ffa9 <__dso_handle+0x3e1>
  40b9f0:	mov    %r14,%rsi
  40b9f3:	callq  405180 <aq_printf_inner@plt>
  40b9f8:	xor    %eax,%eax
  40b9fa:	callq  406590 <db_mdf_exit>
  40b9ff:	jmpq   40b5a7 <dbf_process_for_bp+0x77>
  40ba04:	lea    0x4572(%rip),%rdi        # 40ff7d <__dso_handle+0x3b5>
  40ba0b:	mov    %r14,%rsi
  40ba0e:	callq  405180 <aq_printf_inner@plt>
  40ba13:	xor    %eax,%eax
  40ba15:	callq  406590 <db_mdf_exit>
  40ba1a:	jmpq   40b573 <dbf_process_for_bp+0x43>
  40ba1f:	lea    0x222d4a(%rip),%r9        # 62e770 <pemnt_magic>
  40ba26:	mov    %eax,%edi
  40ba28:	mov    (%r9),%esi
  40ba2b:	jmpq   40b865 <dbf_process_for_bp+0x335>
  40ba30:	lea    0x455d(%rip),%rdi        # 40ff94 <__dso_handle+0x3cc>
  40ba37:	mov    %r14,%rsi
  40ba3a:	xor    %eax,%eax
  40ba3c:	callq  405180 <aq_printf_inner@plt>
  40ba41:	xor    %eax,%eax
  40ba43:	callq  406590 <db_mdf_exit>
  40ba48:	lea    0x21f9f5(%rip),%rdx        # 62b444 <file>
  40ba4f:	mov    (%rdx),%edi
  40ba51:	jmpq   40b58f <dbf_process_for_bp+0x5f>
  40ba56:	mov    %r11,%rdi
  40ba59:	movzbl %al,%esi
  40ba5c:	mov    %r11,0x8(%rsp)
  40ba61:	callq  404de0 <os_file_gen_page_checksum@plt>
  40ba66:	mov    0x8(%rsp),%rdi
  40ba6b:	mov    %eax,0x18(%rdi)
  40ba6e:	jmpq   40b896 <dbf_process_for_bp+0x366>
  40ba73:	mov    0x0(%r13),%rdx
  40ba77:	lea    0x21f9c6(%rip),%r13        # 62b444 <file>
  40ba7e:	xor    %esi,%esi
  40ba80:	mov    $0x100000,%ecx
  40ba85:	mov    0x0(%r13),%edi
  40ba89:	callq  404ee0 <os_file_write_by_offset@plt>
  40ba8e:	test   %eax,%eax
  40ba90:	jne    40baa3 <dbf_process_for_bp+0x573>
  40ba92:	lea    0x45a6(%rip),%rdi        # 41003f <__dso_handle+0x477>
  40ba99:	callq  405180 <aq_printf_inner@plt>
  40ba9e:	jmpq   40b957 <dbf_process_for_bp+0x427>
  40baa3:	lea    0x45aa(%rip),%rdi        # 410054 <__dso_handle+0x48c>
  40baaa:	xor    %eax,%eax
  40baac:	callq  405180 <aq_printf_inner@plt>
  40bab1:	jmpq   40b957 <dbf_process_for_bp+0x427>
  40bab6:	mov    (%r15),%edi
  40bab9:	mov    %eax,%esi
  40babb:	jmpq   40b865 <dbf_process_for_bp+0x335>

000000000040bac0 <dbf_process>:
  40bac0:	lea    0x222799(%rip),%rax        # 62e260 <g_dmmdf_para>
  40bac7:	cmpl   $0x1,0x328(%rax)
  40bace:	je     40c09d <dbf_process+0x5dd>
  40bad4:	push   %r15
  40bad6:	push   %r14
  40bad8:	push   %r13
  40bada:	push   %r12
  40badc:	push   %rbp
  40badd:	push   %rbx
  40bade:	sub    $0x8,%rsp
  40bae2:	lea    0x222e97(%rip),%rdx        # 62e980 <bufx>
  40bae9:	lea    0x222cb0(%rip),%rbp        # 62e7a0 <fil_path>
  40baf0:	lea    0x220d91(%rip),%r14        # 62c888 <buf>
  40baf7:	add    $0x1ff,%rdx
  40bafe:	mov    %rbp,%rdi
  40bb01:	and    $0xfffffffffffffe00,%rdx
  40bb08:	mov    %rdx,(%r14)
  40bb0b:	callq  405540 <.plt.got>
  40bb10:	test   %eax,%eax
  40bb12:	je     40c05e <dbf_process+0x59e>
  40bb18:	mov    %rbp,%rdi
  40bb1b:	callq  404ef0 <os_file_open_normal@plt>
  40bb20:	lea    0x21f91d(%rip),%rcx        # 62b444 <file>
  40bb27:	cmp    $0xffffffff,%eax
  40bb2a:	mov    %eax,%edi
  40bb2c:	mov    %eax,(%rcx)
  40bb2e:	je     40c136 <dbf_process+0x676>
  40bb34:	mov    (%r14),%rdx
  40bb37:	xor    %esi,%esi
  40bb39:	mov    $0x100000,%ecx
  40bb3e:	callq  405350 <os_file_read_by_offset@plt>
  40bb43:	test   %eax,%eax
  40bb45:	je     40c026 <dbf_process+0x566>
  40bb4b:	mov    (%r14),%r12
  40bb4e:	lea    0x222deb(%rip),%rsi        # 62e940 <group_id>
  40bb55:	lea    0x222c04(%rip),%r9        # 62e760 <file_id>
  40bb5c:	lea    0x32303d(%rip),%r11        # 72eba0 <page_no>
  40bb63:	movzwl (%r12),%edi
  40bb68:	movzwl 0x2(%r12),%r8d
  40bb6e:	mov    0x4(%r12),%r10d
  40bb73:	test   %di,%di
  40bb76:	mov    %di,(%rsi)
  40bb79:	mov    %r8d,(%r9)
  40bb7c:	mov    %r10d,(%r11)
  40bb7f:	jne    40bb8a <dbf_process+0xca>
  40bb81:	test   %r8d,%r8d
  40bb84:	je     40bffb <dbf_process+0x53b>
  40bb8a:	lea    0x526f(%rip),%rdi        # 410e00 <__dso_handle+0x1238>
  40bb91:	mov    %rbp,%rsi
  40bb94:	xor    %eax,%eax
  40bb96:	callq  405180 <aq_printf_inner@plt>
  40bb9b:	xor    %eax,%eax
  40bb9d:	callq  406590 <db_mdf_exit>
  40bba2:	mov    0x84(%r12),%eax
  40bbaa:	lea    0x222bc3(%rip),%r13        # 62e774 <page_size>
  40bbb1:	test   $0xfff,%eax
  40bbb6:	mov    %eax,0x0(%r13)
  40bbba:	jne    40c041 <dbf_process+0x581>
  40bbc0:	cmpb   $0x13,0x14(%r12)
  40bbc6:	je     40bbe0 <dbf_process+0x120>
  40bbc8:	lea    0x5161(%rip),%rdi        # 410d30 <__dso_handle+0x1168>
  40bbcf:	mov    %rbp,%rsi
  40bbd2:	xor    %eax,%eax
  40bbd4:	callq  405180 <aq_printf_inner@plt>
  40bbd9:	xor    %eax,%eax
  40bbdb:	callq  406590 <db_mdf_exit>
  40bbe0:	lea    0x222b8d(%rip),%r15        # 62e774 <page_size>
  40bbe7:	mov    (%r14),%rdx
  40bbea:	mov    (%r15),%r12d
  40bbed:	lea    0x0(,%r12,4),%ebx
  40bbf5:	add    %rdx,%rbx
  40bbf8:	cmpb   $0x64,0x14(%rbx)
  40bbfc:	je     40bc24 <dbf_process+0x164>
  40bbfe:	lea    0x512b(%rip),%rdi        # 410d30 <__dso_handle+0x1168>
  40bc05:	mov    %rbp,%rsi
  40bc08:	xor    %eax,%eax
  40bc0a:	callq  405180 <aq_printf_inner@plt>
  40bc0f:	xor    %eax,%eax
  40bc11:	callq  406590 <db_mdf_exit>
  40bc16:	lea    0x222b57(%rip),%rbp        # 62e774 <page_size>
  40bc1d:	mov    (%r14),%rdx
  40bc20:	mov    0x0(%rbp),%r12d
  40bc24:	add    %r12,%rdx
  40bc27:	movzbl 0x204(%rbx),%r9d
  40bc2f:	mov    0x2f(%rbx),%ecx
  40bc32:	movzwl 0x6c(%rdx),%r11d
  40bc37:	mov    0x68(%rdx),%eax
  40bc3a:	movabs $0xffffffffffff,%r15
  40bc44:	lea    0x322f95(%rip),%rdi        # 72ebe0 <db_magic>
  40bc4b:	mov    0x3d1(%rbx),%r8d
  40bc52:	lea    0x222b17(%rip),%rsi        # 62e770 <pemnt_magic>
  40bc59:	lea    0x222948(%rip),%r10        # 62e5a8 <enable_page_check>
  40bc60:	lea    0x322f51(%rip),%r13        # 72ebb8 <next_trxid>
  40bc67:	shl    $0x20,%r11
  40bc6b:	mov    %ecx,(%rdi)
  40bc6d:	add    %rax,%r11
  40bc70:	mov    %r8d,(%rsi)
  40bc73:	mov    %r9b,(%r10)
  40bc76:	cmp    %r15,%r11
  40bc79:	mov    %r11,0x0(%r13)
  40bc7d:	je     40c079 <dbf_process+0x5b9>
  40bc83:	xor    %eax,%eax
  40bc85:	callq  40b4a0 <show_dbf_info>
  40bc8a:	mov    0x21f2b7(%rip),%rbp        # 62af48 <stdin@GLIBC_2.2.5>
  40bc91:	lea    0x222928(%rip),%rbx        # 62e5c0 <org_input>
  40bc98:	lea    0x220be1(%rip),%r13        # 62c880 <input>
  40bc9f:	nop
  40bca0:	lea    0x51c9(%rip),%rdi        # 410e70 <__dso_handle+0x12a8>
  40bca7:	xor    %eax,%eax
  40bca9:	mov    %rbx,%r12
  40bcac:	callq  405180 <aq_printf_inner@plt>
  40bcb1:	mov    0x0(%rbp),%rdi
  40bcb5:	callq  405160 <fflush@plt>
  40bcba:	mov    0x0(%rbp),%rdx
  40bcbe:	mov    $0x80,%esi
  40bcc3:	mov    %rbx,%rdi
  40bcc6:	callq  405320 <fgets@plt>
  40bccb:	cmpb   $0x20,(%rbx)
  40bcce:	jne    40bcdb <dbf_process+0x21b>
  40bcd0:	add    $0x1,%r12
  40bcd4:	cmpb   $0x20,(%r12)
  40bcd9:	je     40bcd0 <dbf_process+0x210>
  40bcdb:	mov    %r12,%rdi
  40bcde:	callq  404e50 <strlen@plt>
  40bce3:	test   %eax,%eax
  40bce5:	je     40bd04 <dbf_process+0x244>
  40bce7:	mov    %eax,%ecx
  40bce9:	lea    -0x1(%r12,%rcx,1),%rdi
  40bcee:	cmpb   $0x20,(%rdi)
  40bcf1:	jne    40bd04 <dbf_process+0x244>
  40bcf3:	nopl   0x0(%rax,%rax,1)
  40bcf8:	movb   $0x0,(%rdi)
  40bcfb:	sub    $0x1,%rdi
  40bcff:	cmpb   $0x20,(%rdi)
  40bd02:	je     40bcf8 <dbf_process+0x238>
  40bd04:	movzbl (%r12),%r8d
  40bd09:	mov    %r12,0x0(%r13)
  40bd0d:	and    $0xffffffdf,%r8d
  40bd11:	cmp    $0x51,%r8b
  40bd15:	je     40c127 <dbf_process+0x667>
  40bd1b:	xor    %esi,%esi
  40bd1d:	mov    %r12,%rdi
  40bd20:	mov    $0xa,%edx
  40bd25:	callq  405260 <strtol@plt>
  40bd2a:	lea    0x322e9b(%rip),%r12        # 72ebcc <value>
  40bd31:	mov    %ax,(%r12)
  40bd36:	sub    $0x1,%eax
  40bd39:	cmp    $0x3,%ax
  40bd3d:	jbe    40bd58 <dbf_process+0x298>
  40bd3f:	lea    0x451e(%rip),%rdi        # 410264 <__dso_handle+0x69c>
  40bd46:	xor    %eax,%eax
  40bd48:	callq  405180 <aq_printf_inner@plt>
  40bd4d:	jmpq   40bca0 <dbf_process+0x1e0>
  40bd52:	nopw   0x0(%rax,%rax,1)
  40bd58:	lea    0x4513(%rip),%rdi        # 410272 <__dso_handle+0x6aa>
  40bd5f:	xor    %eax,%eax
  40bd61:	mov    %rbx,%r15
  40bd64:	callq  405180 <aq_printf_inner@plt>
  40bd69:	mov    0x0(%rbp),%rdi
  40bd6d:	callq  405160 <fflush@plt>
  40bd72:	mov    0x0(%rbp),%rdx
  40bd76:	mov    $0x80,%esi
  40bd7b:	mov    %rbx,%rdi
  40bd7e:	callq  405320 <fgets@plt>
  40bd83:	cmpb   $0x20,(%rbx)
  40bd86:	jne    40bd9a <dbf_process+0x2da>
  40bd88:	nopl   0x0(%rax,%rax,1)
  40bd90:	add    $0x1,%r15
  40bd94:	cmpb   $0x20,(%r15)
  40bd98:	je     40bd90 <dbf_process+0x2d0>
  40bd9a:	mov    %r15,%rdi
  40bd9d:	callq  404e50 <strlen@plt>
  40bda2:	test   %eax,%eax
  40bda4:	je     40bdc6 <dbf_process+0x306>
  40bda6:	mov    %eax,%esi
  40bda8:	lea    -0x1(%r15,%rsi,1),%r9
  40bdad:	cmpb   $0x20,(%r9)
  40bdb1:	jne    40bdc6 <dbf_process+0x306>
  40bdb3:	nopl   0x0(%rax,%rax,1)
  40bdb8:	movb   $0x0,(%r9)
  40bdbc:	sub    $0x1,%r9
  40bdc0:	cmpb   $0x20,(%r9)
  40bdc4:	je     40bdb8 <dbf_process+0x2f8>
  40bdc6:	mov    %r15,%rdi
  40bdc9:	mov    %r15,0x0(%r13)
  40bdcd:	callq  404e50 <strlen@plt>
  40bdd2:	movzwl (%r12),%r10d
  40bdd7:	sub    $0x1,%eax
  40bdda:	movb   $0x0,(%r15,%rax,1)
  40bddf:	cmp    $0x2,%r10w
  40bde4:	je     40bf96 <dbf_process+0x4d6>
  40bdea:	jbe    40be30 <dbf_process+0x370>
  40bdec:	cmp    $0x3,%r10w
  40bdf1:	je     40bfcb <dbf_process+0x50b>
  40bdf7:	cmp    $0x4,%r10w
  40bdfc:	jne    40be75 <dbf_process+0x3b5>
  40bdfe:	xor    %edx,%edx
  40be00:	xor    %esi,%esi
  40be02:	mov    %r15,%rdi
  40be05:	callq  404dd0 <strtoul@plt>
  40be0a:	lea    0x222797(%rip),%r12        # 62e5a8 <enable_page_check>
  40be11:	test   %al,%al
  40be13:	mov    %al,(%r12)
  40be17:	je     40c18c <dbf_process+0x6cc>
  40be1d:	lea    0x50bc(%rip),%rdi        # 410ee0 <__dso_handle+0x1318>
  40be24:	xor    %eax,%eax
  40be26:	callq  405180 <aq_printf_inner@plt>
  40be2b:	jmpq   40bca0 <dbf_process+0x1e0>
  40be30:	cmp    $0x1,%r10w
  40be35:	jne    40be75 <dbf_process+0x3b5>
  40be37:	xor    %edx,%edx
  40be39:	xor    %esi,%esi
  40be3b:	mov    %r15,%rdi
  40be3e:	callq  404dd0 <strtoul@plt>
  40be43:	lea    0x322d96(%rip),%r11        # 72ebe0 <db_magic>
  40be4a:	mov    0x0(%r13),%rdx
  40be4e:	mov    %eax,(%r11)
  40be51:	cmpb   $0x2d,(%rdx)
  40be54:	je     40be62 <dbf_process+0x3a2>
  40be56:	lea    -0x1(%rax),%ecx
  40be59:	cmp    $0xfffffffd,%ecx
  40be5c:	jbe    40c009 <dbf_process+0x549>
  40be62:	lea    0x494f(%rip),%rdi        # 4107b8 <__dso_handle+0xbf0>
  40be69:	xor    %eax,%eax
  40be6b:	callq  405180 <aq_printf_inner@plt>
  40be70:	jmpq   40bca0 <dbf_process+0x1e0>
  40be75:	lea    0x22272c(%rip),%r10        # 62e5a8 <enable_page_check>
  40be7c:	lea    0x322d5d(%rip),%r12        # 72ebe0 <db_magic>
  40be83:	lea    0x2228e6(%rip),%rax        # 62e770 <pemnt_magic>
  40be8a:	movzbl (%r10),%r11d
  40be8e:	mov    (%r12),%r15d
  40be92:	mov    (%rax),%r9d
  40be95:	lea    0x2228d8(%rip),%rcx        # 62e774 <page_size>
  40be9c:	mov    (%r14),%rsi
  40be9f:	mov    (%rcx),%edx
  40bea1:	lea    0x0(,%rdx,4),%r12d
  40bea9:	add    %rsi,%r12
  40beac:	test   %r11b,%r11b
  40beaf:	mov    %r15d,0x2f(%r12)
  40beb4:	mov    %r9d,0x3d1(%r12)
  40bebc:	mov    %r11b,0x204(%r12)
  40bec4:	jne    40c0a4 <dbf_process+0x5e4>
  40beca:	add    %rdx,%rsi
  40becd:	lea    0x322ce4(%rip),%rdx        # 72ebb8 <next_trxid>
  40bed4:	mov    (%rdx),%rdi
  40bed7:	mov    %edi,0xc8(%rsi)
  40bedd:	sar    $0x20,%rdi
  40bee1:	mov    %di,0xcc(%rsi)
  40bee8:	xor    %eax,%eax
  40beea:	callq  40b4a0 <show_dbf_info>
  40beef:	lea    0x4eda(%rip),%rdi        # 410dd0 <__dso_handle+0x1208>
  40bef6:	xor    %eax,%eax
  40bef8:	callq  405180 <aq_printf_inner@plt>
  40befd:	mov    0x0(%rbp),%rdi
  40bf01:	callq  405160 <fflush@plt>
  40bf06:	mov    0x0(%rbp),%rdx
  40bf0a:	mov    $0x2,%esi
  40bf0f:	mov    %rbx,%rdi
  40bf12:	callq  405320 <fgets@plt>
  40bf17:	cmpb   $0x20,(%rbx)
  40bf1a:	jne    40bf29 <dbf_process+0x469>
  40bf1c:	nopl   0x0(%rax)
  40bf20:	add    $0x1,%rbx
  40bf24:	cmpb   $0x20,(%rbx)
  40bf27:	je     40bf20 <dbf_process+0x460>
  40bf29:	mov    %rbx,%rdi
  40bf2c:	callq  404e50 <strlen@plt>
  40bf31:	test   %eax,%eax
  40bf33:	je     40bf56 <dbf_process+0x496>
  40bf35:	mov    %eax,%ebp
  40bf37:	lea    -0x1(%rbx,%rbp,1),%r10
  40bf3c:	cmpb   $0x20,(%r10)
  40bf40:	jne    40bf56 <dbf_process+0x496>
  40bf42:	nopw   0x0(%rax,%rax,1)
  40bf48:	movb   $0x0,(%r10)
  40bf4c:	sub    $0x1,%r10
  40bf50:	cmpb   $0x20,(%r10)
  40bf54:	je     40bf48 <dbf_process+0x488>
  40bf56:	mov    %rbx,0x0(%r13)
  40bf5a:	movzbl (%rbx),%ebx
  40bf5d:	and    $0xffffffdf,%ebx
  40bf60:	cmp    $0x59,%bl
  40bf63:	je     40c0f9 <dbf_process+0x639>
  40bf69:	lea    0x21f4d4(%rip),%r13        # 62b444 <file>
  40bf70:	mov    0x0(%r13),%edi
  40bf74:	callq  405130 <os_file_flush@plt>
  40bf79:	lea    0x21f4c4(%rip),%r11        # 62b444 <file>
  40bf80:	mov    (%r11),%edi
  40bf83:	add    $0x8,%rsp
  40bf87:	pop    %rbx
  40bf88:	pop    %rbp
  40bf89:	pop    %r12
  40bf8b:	pop    %r13
  40bf8d:	pop    %r14
  40bf8f:	pop    %r15
  40bf91:	jmpq   405120 <os_file_close@plt>
  40bf96:	xor    %esi,%esi
  40bf98:	mov    $0xa,%edx
  40bf9d:	mov    %r15,%rdi
  40bfa0:	callq  404d30 <strtoll@plt>
  40bfa5:	lea    0x322c0c(%rip),%r8        # 72ebb8 <next_trxid>
  40bfac:	test   %rax,%rax
  40bfaf:	mov    %rax,(%r8)
  40bfb2:	jne    40be75 <dbf_process+0x3b5>
  40bfb8:	lea    0x4ef9(%rip),%rdi        # 410eb8 <__dso_handle+0x12f0>
  40bfbf:	xor    %eax,%eax
  40bfc1:	callq  405180 <aq_printf_inner@plt>
  40bfc6:	jmpq   40bca0 <dbf_process+0x1e0>
  40bfcb:	xor    %esi,%esi
  40bfcd:	xor    %edx,%edx
  40bfcf:	mov    %r15,%rdi
  40bfd2:	callq  404dd0 <strtoul@plt>
  40bfd7:	lea    0x222792(%rip),%rsi        # 62e770 <pemnt_magic>
  40bfde:	test   %eax,%eax
  40bfe0:	mov    %eax,(%rsi)
  40bfe2:	jne    40c16f <dbf_process+0x6af>
  40bfe8:	lea    0x4db9(%rip),%rdi        # 410da8 <__dso_handle+0x11e0>
  40bfef:	xor    %eax,%eax
  40bff1:	callq  405180 <aq_printf_inner@plt>
  40bff6:	jmpq   40bca0 <dbf_process+0x1e0>
  40bffb:	test   %r10d,%r10d
  40bffe:	je     40bba2 <dbf_process+0xe2>
  40c004:	jmpq   40bb8a <dbf_process+0xca>
  40c009:	lea    0x222760(%rip),%rdi        # 62e770 <pemnt_magic>
  40c010:	lea    0x222591(%rip),%r8        # 62e5a8 <enable_page_check>
  40c017:	mov    %eax,%r15d
  40c01a:	mov    (%rdi),%r9d
  40c01d:	movzbl (%r8),%r11d
  40c021:	jmpq   40be95 <dbf_process+0x3d5>
  40c026:	lea    0x3f7c(%rip),%rdi        # 40ffa9 <__dso_handle+0x3e1>
  40c02d:	mov    %rbp,%rsi
  40c030:	callq  405180 <aq_printf_inner@plt>
  40c035:	xor    %eax,%eax
  40c037:	callq  406590 <db_mdf_exit>
  40c03c:	jmpq   40bb4b <dbf_process+0x8b>
  40c041:	lea    0x4df8(%rip),%rdi        # 410e40 <__dso_handle+0x1278>
  40c048:	mov    %rbp,%rsi
  40c04b:	xor    %eax,%eax
  40c04d:	callq  405180 <aq_printf_inner@plt>
  40c052:	xor    %eax,%eax
  40c054:	callq  406590 <db_mdf_exit>
  40c059:	jmpq   40bbc0 <dbf_process+0x100>
  40c05e:	lea    0x3f18(%rip),%rdi        # 40ff7d <__dso_handle+0x3b5>
  40c065:	mov    %rbp,%rsi
  40c068:	callq  405180 <aq_printf_inner@plt>
  40c06d:	xor    %eax,%eax
  40c06f:	callq  406590 <db_mdf_exit>
  40c074:	jmpq   40bb18 <dbf_process+0x58>
  40c079:	movzwl 0xcc(%rdx),%ebx
  40c080:	mov    0xc8(%rdx),%edx
  40c086:	lea    0x322b2b(%rip),%rbp        # 72ebb8 <next_trxid>
  40c08d:	shl    $0x20,%rbx
  40c091:	add    %rdx,%rbx
  40c094:	mov    %rbx,0x0(%rbp)
  40c098:	jmpq   40bc83 <dbf_process+0x1c3>
  40c09d:	xor    %eax,%eax
  40c09f:	jmpq   40b530 <dbf_process_for_bp>
  40c0a4:	mov    $0x1,%esi
  40c0a9:	mov    %r12,%rdi
  40c0ac:	callq  404de0 <os_file_gen_page_checksum@plt>
  40c0b1:	lea    0x2226bc(%rip),%r8        # 62e774 <page_size>
  40c0b8:	mov    %eax,0x18(%r12)
  40c0bd:	mov    $0x1,%esi
  40c0c2:	lea    0x322aef(%rip),%rax        # 72ebb8 <next_trxid>
  40c0c9:	mov    (%r8),%edx
  40c0cc:	mov    (%rax),%r9
  40c0cf:	mov    %edx,%r15d
  40c0d2:	add    (%r14),%r15
  40c0d5:	mov    %r9d,0xc8(%r15)
  40c0dc:	sar    $0x20,%r9
  40c0e0:	mov    %r15,%rdi
  40c0e3:	mov    %r9w,0xcc(%r15)
  40c0eb:	callq  404de0 <os_file_gen_page_checksum@plt>
  40c0f0:	mov    %eax,0x18(%r15)
  40c0f4:	jmpq   40bee8 <dbf_process+0x428>
  40c0f9:	mov    (%r14),%rdx
  40c0fc:	lea    0x21f341(%rip),%r14        # 62b444 <file>
  40c103:	xor    %esi,%esi
  40c105:	mov    $0x100000,%ecx
  40c10a:	mov    (%r14),%edi
  40c10d:	callq  404ee0 <os_file_write_by_offset@plt>
  40c112:	test   %eax,%eax
  40c114:	jne    40c15c <dbf_process+0x69c>
  40c116:	lea    0x3f22(%rip),%rdi        # 41003f <__dso_handle+0x477>
  40c11d:	callq  405180 <aq_printf_inner@plt>
  40c122:	jmpq   40bf69 <dbf_process+0x4a9>
  40c127:	add    $0x8,%rsp
  40c12b:	pop    %rbx
  40c12c:	pop    %rbp
  40c12d:	pop    %r12
  40c12f:	pop    %r13
  40c131:	pop    %r14
  40c133:	pop    %r15
  40c135:	retq   
  40c136:	lea    0x3e57(%rip),%rdi        # 40ff94 <__dso_handle+0x3cc>
  40c13d:	mov    %rbp,%rsi
  40c140:	xor    %eax,%eax
  40c142:	callq  405180 <aq_printf_inner@plt>
  40c147:	xor    %eax,%eax
  40c149:	callq  406590 <db_mdf_exit>
  40c14e:	lea    0x21f2ef(%rip),%rbx        # 62b444 <file>
  40c155:	mov    (%rbx),%edi
  40c157:	jmpq   40bb34 <dbf_process+0x74>
  40c15c:	lea    0x3ef1(%rip),%rdi        # 410054 <__dso_handle+0x48c>
  40c163:	xor    %eax,%eax
  40c165:	callq  405180 <aq_printf_inner@plt>
  40c16a:	jmpq   40bf69 <dbf_process+0x4a9>
  40c16f:	lea    0x322a6a(%rip),%rdx        # 72ebe0 <db_magic>
  40c176:	lea    0x22242b(%rip),%rdi        # 62e5a8 <enable_page_check>
  40c17d:	mov    %eax,%r9d
  40c180:	mov    (%rdx),%r15d
  40c183:	movzbl (%rdi),%r11d
  40c187:	jmpq   40be95 <dbf_process+0x3d5>
  40c18c:	lea    0x2225e1(%rip),%r9        # 62e774 <page_size>
  40c193:	lea    0x2225d6(%rip),%rax        # 62e770 <pemnt_magic>
  40c19a:	lea    0x322a3f(%rip),%r11        # 72ebe0 <db_magic>
  40c1a1:	mov    (%r14),%rsi
  40c1a4:	mov    (%r9),%edx
  40c1a7:	mov    (%rax),%r15d
  40c1aa:	mov    (%r11),%ecx
  40c1ad:	lea    0x0(,%rdx,4),%r10d
  40c1b5:	add    %rsi,%r10
  40c1b8:	mov    %ecx,0x2f(%r10)
  40c1bc:	mov    %r15d,0x3d1(%r10)
  40c1c3:	movb   $0x0,0x204(%r10)
  40c1cb:	jmpq   40beca <dbf_process+0x40a>

000000000040c1d0 <db_dbf_help_info_cn>:
  40c1d0:	push   %r13
  40c1d2:	lea    0x57c7(%rip),%rsi        # 4119a0 <__dso_handle+0x1dd8>
  40c1d9:	mov    $0x7ba0,%edx
  40c1de:	push   %r12
  40c1e0:	push   %rbp
  40c1e1:	push   %rbx
  40c1e2:	sub    $0x12268,%rsp
  40c1e9:	lea    0x2b20(%rsp),%r12
  40c1f1:	lea    0xa6c0(%rsp),%r13
  40c1f9:	lea    0x20(%rsp),%rbx
  40c1fe:	lea    0xb20(%rsp),%rbp
  40c206:	mov    %r12,%rdi
  40c209:	callq  404fd0 <memcpy@plt>
  40c20e:	lea    0xd32b(%rip),%rsi        # 419540 <__dso_handle+0x9978>
  40c215:	mov    $0x7ba0,%edx
  40c21a:	mov    %r13,%rdi
  40c21d:	callq  404fd0 <memcpy@plt>
  40c222:	lea    0x4062(%rip),%rdx        # 41028b <__dso_handle+0x6c3>
  40c229:	lea    0x4077(%rip),%rsi        # 4102a7 <__dso_handle+0x6df>
  40c230:	mov    %rbx,%rdi
  40c233:	xor    %eax,%eax
  40c235:	callq  404d40 <sprintf@plt>
  40c23a:	lea    0x100(%rbx),%rdi
  40c241:	lea    0x406e(%rip),%rdx        # 4102b6 <__dso_handle+0x6ee>
  40c248:	lea    0x4079(%rip),%rsi        # 4102c8 <__dso_handle+0x700>
  40c24f:	xor    %eax,%eax
  40c251:	callq  404d40 <sprintf@plt>
  40c256:	lea    0x200(%rbx),%rdi
  40c25d:	lea    0x4052(%rip),%rdx        # 4102b6 <__dso_handle+0x6ee>
  40c264:	lea    0x4076(%rip),%rsi        # 4102e1 <__dso_handle+0x719>
  40c26b:	xor    %eax,%eax
  40c26d:	callq  404d40 <sprintf@plt>
  40c272:	lea    0x300(%rbx),%rdi
  40c279:	lea    0x4036(%rip),%rdx        # 4102b6 <__dso_handle+0x6ee>
  40c280:	lea    0x4075(%rip),%rsi        # 4102fc <__dso_handle+0x734>
  40c287:	xor    %eax,%eax
  40c289:	callq  404d40 <sprintf@plt>
  40c28e:	lea    0x400(%rbx),%rdi
  40c295:	lea    0x401a(%rip),%rdx        # 4102b6 <__dso_handle+0x6ee>
  40c29c:	lea    0x4076(%rip),%rsi        # 410319 <__dso_handle+0x751>
  40c2a3:	xor    %eax,%eax
  40c2a5:	callq  404d40 <sprintf@plt>
  40c2aa:	lea    0x500(%rbx),%rdi
  40c2b1:	lea    0x3ffe(%rip),%rdx        # 4102b6 <__dso_handle+0x6ee>
  40c2b8:	lea    0x4077(%rip),%rsi        # 410336 <__dso_handle+0x76e>
  40c2bf:	xor    %eax,%eax
  40c2c1:	callq  404d40 <sprintf@plt>
  40c2c6:	lea    0x600(%rbx),%rdi
  40c2cd:	lea    0x3fe2(%rip),%rdx        # 4102b6 <__dso_handle+0x6ee>
  40c2d4:	lea    0x4078(%rip),%rsi        # 410353 <__dso_handle+0x78b>
  40c2db:	xor    %eax,%eax
  40c2dd:	callq  404d40 <sprintf@plt>
  40c2e2:	lea    0x700(%rbx),%rdi
  40c2e9:	lea    0x3fc6(%rip),%rdx        # 4102b6 <__dso_handle+0x6ee>
  40c2f0:	lea    0x4079(%rip),%rsi        # 410370 <__dso_handle+0x7a8>
  40c2f7:	xor    %eax,%eax
  40c2f9:	callq  404d40 <sprintf@plt>
  40c2fe:	lea    0x800(%rbx),%rdi
  40c305:	lea    0x3faa(%rip),%rdx        # 4102b6 <__dso_handle+0x6ee>
  40c30c:	lea    0x4006(%rip),%rsi        # 410319 <__dso_handle+0x751>
  40c313:	xor    %eax,%eax
  40c315:	callq  404d40 <sprintf@plt>
  40c31a:	lea    0x900(%rbx),%rdi
  40c321:	lea    0x3f8e(%rip),%rdx        # 4102b6 <__dso_handle+0x6ee>
  40c328:	lea    0x405e(%rip),%rsi        # 41038d <__dso_handle+0x7c5>
  40c32f:	xor    %eax,%eax
  40c331:	callq  404d40 <sprintf@plt>
  40c336:	lea    0xa00(%rbx),%rdi
  40c33d:	lea    0x3f72(%rip),%rdx        # 4102b6 <__dso_handle+0x6ee>
  40c344:	lea    0x4bc5(%rip),%rsi        # 410f10 <__dso_handle+0x1348>
  40c34b:	xor    %eax,%eax
  40c34d:	callq  404d40 <sprintf@plt>
  40c352:	movswl 0x221ec7(%rip),%eax        # 62e220 <g_local_langid>
  40c359:	lea    0x4042(%rip),%rdx        # 4103a2 <__dso_handle+0x7da>
  40c360:	xor    %ecx,%ecx
  40c362:	xor    %r8d,%r8d
  40c365:	movl   $0xb,0x8(%rsp)
  40c36d:	movq   $0x0,(%rsp)
  40c375:	mov    %rbx,%r9
  40c378:	mov    $0x1ffc,%esi
  40c37d:	mov    %rbp,%rdi
  40c380:	mov    %eax,0x10(%rsp)
  40c384:	callq  404e90 <mout_build_format_and_example_help_info@plt>
  40c389:	mov    0x221e91(%rip),%ecx        # 62e220 <g_local_langid>
  40c38f:	test   %ecx,%ecx
  40c391:	je     40c3c0 <db_dbf_help_info_cn+0x1f0>
  40c397:	cmp    $0x2,%ecx
  40c39a:	je     40c3e0 <db_dbf_help_info_cn+0x210>
  40c39c:	movswl 0x221e81(%rip),%esi        # 62e224 <g_local_coding>
  40c3a3:	mov    %rbp,%rdi
  40c3a6:	callq  405370 <mout_show_help_info_with_local@plt>
  40c3ab:	add    $0x12268,%rsp
  40c3b2:	pop    %rbx
  40c3b3:	pop    %rbp
  40c3b4:	pop    %r12
  40c3b6:	pop    %r13
  40c3b8:	retq   
  40c3b9:	nopl   0x0(%rax)
  40c3c0:	mov    %eax,%edi
  40c3c2:	mov    $0x1ffc,%esi
  40c3c7:	xor    %r8d,%r8d
  40c3ca:	lea    0x0(%rbp,%rdi,1),%rdi
  40c3cf:	sub    %eax,%esi
  40c3d1:	mov    $0x17,%cl
  40c3d3:	mov    %r12,%rdx
  40c3d6:	callq  405240 <mout_build_keyword_help_info@plt>
  40c3db:	jmp    40c39c <db_dbf_help_info_cn+0x1cc>
  40c3dd:	nopl   (%rax)
  40c3e0:	mov    %eax,%edx
  40c3e2:	mov    $0x1ffc,%esi
  40c3e7:	mov    $0x2,%r8d
  40c3ed:	lea    0x0(%rbp,%rdx,1),%rdi
  40c3f2:	sub    %eax,%esi
  40c3f4:	mov    $0x17,%ecx
  40c3f9:	mov    %r13,%rdx
  40c3fc:	callq  405240 <mout_build_keyword_help_info@plt>
  40c401:	jmp    40c39c <db_dbf_help_info_cn+0x1cc>
  40c403:	nopl   (%rax)
  40c406:	nopw   %cs:0x0(%rax,%rax,1)

000000000040c410 <db_dbf_help_info_en>:
  40c410:	push   %r12
  40c412:	lea    0x14cc7(%rip),%rsi        # 4210e0 <__dso_handle+0x11518>
  40c419:	mov    $0x8100,%edx
  40c41e:	push   %rbp
  40c41f:	push   %rbx
  40c420:	sub    $0xac20,%rsp
  40c427:	lea    0x2b20(%rsp),%r12
  40c42f:	lea    0x20(%rsp),%rbx
  40c434:	lea    0xb20(%rsp),%rbp
  40c43c:	mov    %r12,%rdi
  40c43f:	callq  404fd0 <memcpy@plt>
  40c444:	lea    0x3e40(%rip),%rdx        # 41028b <__dso_handle+0x6c3>
  40c44b:	lea    0x3e55(%rip),%rsi        # 4102a7 <__dso_handle+0x6df>
  40c452:	mov    %rbx,%rdi
  40c455:	xor    %eax,%eax
  40c457:	callq  404d40 <sprintf@plt>
  40c45c:	lea    0x100(%rbx),%rdi
  40c463:	lea    0x3e4c(%rip),%rdx        # 4102b6 <__dso_handle+0x6ee>
  40c46a:	lea    0x3e57(%rip),%rsi        # 4102c8 <__dso_handle+0x700>
  40c471:	xor    %eax,%eax
  40c473:	callq  404d40 <sprintf@plt>
  40c478:	lea    0x200(%rbx),%rdi
  40c47f:	lea    0x3e30(%rip),%rdx        # 4102b6 <__dso_handle+0x6ee>
  40c486:	lea    0x3e54(%rip),%rsi        # 4102e1 <__dso_handle+0x719>
  40c48d:	xor    %eax,%eax
  40c48f:	callq  404d40 <sprintf@plt>
  40c494:	lea    0x300(%rbx),%rdi
  40c49b:	lea    0x3e14(%rip),%rdx        # 4102b6 <__dso_handle+0x6ee>
  40c4a2:	lea    0x3e53(%rip),%rsi        # 4102fc <__dso_handle+0x734>
  40c4a9:	xor    %eax,%eax
  40c4ab:	callq  404d40 <sprintf@plt>
  40c4b0:	lea    0x400(%rbx),%rdi
  40c4b7:	lea    0x3df8(%rip),%rdx        # 4102b6 <__dso_handle+0x6ee>
  40c4be:	lea    0x3e54(%rip),%rsi        # 410319 <__dso_handle+0x751>
  40c4c5:	xor    %eax,%eax
  40c4c7:	callq  404d40 <sprintf@plt>
  40c4cc:	lea    0x500(%rbx),%rdi
  40c4d3:	lea    0x3ddc(%rip),%rdx        # 4102b6 <__dso_handle+0x6ee>
  40c4da:	lea    0x3e55(%rip),%rsi        # 410336 <__dso_handle+0x76e>
  40c4e1:	xor    %eax,%eax
  40c4e3:	callq  404d40 <sprintf@plt>
  40c4e8:	lea    0x600(%rbx),%rdi
  40c4ef:	lea    0x3dc0(%rip),%rdx        # 4102b6 <__dso_handle+0x6ee>
  40c4f6:	lea    0x3e56(%rip),%rsi        # 410353 <__dso_handle+0x78b>
  40c4fd:	xor    %eax,%eax
  40c4ff:	callq  404d40 <sprintf@plt>
  40c504:	lea    0x700(%rbx),%rdi
  40c50b:	lea    0x3da4(%rip),%rdx        # 4102b6 <__dso_handle+0x6ee>
  40c512:	lea    0x3e57(%rip),%rsi        # 410370 <__dso_handle+0x7a8>
  40c519:	xor    %eax,%eax
  40c51b:	callq  404d40 <sprintf@plt>
  40c520:	lea    0x800(%rbx),%rdi
  40c527:	lea    0x3d88(%rip),%rdx        # 4102b6 <__dso_handle+0x6ee>
  40c52e:	lea    0x3de4(%rip),%rsi        # 410319 <__dso_handle+0x751>
  40c535:	xor    %eax,%eax
  40c537:	callq  404d40 <sprintf@plt>
  40c53c:	lea    0x900(%rbx),%rdi
  40c543:	lea    0x3d6c(%rip),%rdx        # 4102b6 <__dso_handle+0x6ee>
  40c54a:	lea    0x3e3c(%rip),%rsi        # 41038d <__dso_handle+0x7c5>
  40c551:	xor    %eax,%eax
  40c553:	callq  404d40 <sprintf@plt>
  40c558:	lea    0xa00(%rbx),%rdi
  40c55f:	lea    0x3d50(%rip),%rdx        # 4102b6 <__dso_handle+0x6ee>
  40c566:	lea    0x49a3(%rip),%rsi        # 410f10 <__dso_handle+0x1348>
  40c56d:	xor    %eax,%eax
  40c56f:	callq  404d40 <sprintf@plt>
  40c574:	movswl 0x221ca5(%rip),%eax        # 62e220 <g_local_langid>
  40c57b:	lea    0x3e20(%rip),%rdx        # 4103a2 <__dso_handle+0x7da>
  40c582:	mov    %rbx,%r9
  40c585:	mov    %rbp,%rdi
  40c588:	movl   $0xb,0x8(%rsp)
  40c590:	movq   $0x0,(%rsp)
  40c598:	xor    %r8d,%r8d
  40c59b:	xor    %ecx,%ecx
  40c59d:	mov    $0x1ffc,%esi
  40c5a2:	mov    %eax,0x10(%rsp)
  40c5a6:	callq  404e90 <mout_build_format_and_example_help_info@plt>
  40c5ab:	mov    %eax,%edx
  40c5ad:	mov    $0x1ffc,%esi
  40c5b2:	mov    $0x1,%r8d
  40c5b8:	lea    0x0(%rbp,%rdx,1),%rdi
  40c5bd:	mov    $0x18,%ecx
  40c5c2:	mov    %r12,%rdx
  40c5c5:	sub    %eax,%esi
  40c5c7:	callq  405240 <mout_build_keyword_help_info@plt>
  40c5cc:	lea    0x3ce0(%rip),%rdi        # 4102b3 <__dso_handle+0x6eb>
  40c5d3:	mov    %rbp,%rsi
  40c5d6:	xor    %eax,%eax
  40c5d8:	callq  405180 <aq_printf_inner@plt>
  40c5dd:	mov    $0x1,%edi
  40c5e2:	callq  4052b0 <dm_fflush@plt>
  40c5e7:	add    $0xac20,%rsp
  40c5ee:	pop    %rbx
  40c5ef:	pop    %rbp
  40c5f0:	pop    %r12
  40c5f2:	retq   
  40c5f3:	nopl   (%rax)
  40c5f6:	nopw   %cs:0x0(%rax,%rax,1)

000000000040c600 <db_dbf_help_info>:
  40c600:	sub    $0x8,%rsp
  40c604:	mov    0x21e835(%rip),%rax        # 62ae40 <stdout@GLIBC_2.2.5>
  40c60b:	lea    0x3d98(%rip),%rdx        # 4103aa <__dso_handle+0x7e2>
  40c612:	lea    0x3d94(%rip),%rsi        # 4103ad <__dso_handle+0x7e5>
  40c619:	mov    (%rax),%rdi
  40c61c:	xor    %eax,%eax
  40c61e:	callq  405000 <aq_fprintf_inner@plt>
  40c623:	xor    %eax,%eax
  40c625:	callq  404fa0 <utl_tool_print_version@plt>
  40c62a:	xor    %eax,%eax
  40c62c:	cmpl   $0x1,0x221bed(%rip)        # 62e220 <g_local_langid>
  40c633:	je     40c640 <db_dbf_help_info+0x40>
  40c635:	add    $0x8,%rsp
  40c639:	jmpq   40c1d0 <db_dbf_help_info_cn>
  40c63e:	xchg   %ax,%ax
  40c640:	add    $0x8,%rsp
  40c644:	jmpq   40c410 <db_dbf_help_info_en>
  40c649:	nopl   0x0(%rax)

000000000040c650 <mdf_degrade_get_page_size>:
  40c650:	push   %r12
  40c652:	lea    0x222327(%rip),%rax        # 62e980 <bufx>
  40c659:	mov    %rdi,%r12
  40c65c:	push   %rbp
  40c65d:	lea    0x220224(%rip),%rbp        # 62c888 <buf>
  40c664:	add    $0x1ff,%rax
  40c66a:	push   %rbx
  40c66b:	and    $0xfffffffffffffe00,%rax
  40c671:	mov    %rax,0x0(%rbp)
  40c675:	callq  405540 <.plt.got>
  40c67a:	test   %eax,%eax
  40c67c:	je     40c770 <mdf_degrade_get_page_size+0x120>
  40c682:	mov    %r12,%rdi
  40c685:	callq  404ef0 <os_file_open_normal@plt>
  40c68a:	cmp    $0xffffffff,%eax
  40c68d:	mov    %eax,%ebx
  40c68f:	je     40c79b <mdf_degrade_get_page_size+0x14b>
  40c695:	mov    0x0(%rbp),%rdx
  40c699:	xor    %esi,%esi
  40c69b:	mov    $0x100000,%ecx
  40c6a0:	mov    %ebx,%edi
  40c6a2:	callq  405350 <os_file_read_by_offset@plt>
  40c6a7:	test   %eax,%eax
  40c6a9:	je     40c7c0 <mdf_degrade_get_page_size+0x170>
  40c6af:	mov    0x0(%rbp),%rbp
  40c6b3:	lea    0x222286(%rip),%rcx        # 62e940 <group_id>
  40c6ba:	lea    0x22209f(%rip),%rsi        # 62e760 <file_id>
  40c6c1:	lea    0x3224d8(%rip),%r9        # 72eba0 <page_no>
  40c6c8:	movzwl 0x0(%rbp),%edx
  40c6cc:	mov    %dx,(%rcx)
  40c6cf:	movzwl 0x2(%rbp),%edi
  40c6d3:	test   %dx,%dx
  40c6d6:	mov    %edi,(%rsi)
  40c6d8:	mov    0x4(%rbp),%r8d
  40c6dc:	mov    %r8d,(%r9)
  40c6df:	jne    40c6e5 <mdf_degrade_get_page_size+0x95>
  40c6e1:	test   %edi,%edi
  40c6e3:	je     40c730 <mdf_degrade_get_page_size+0xe0>
  40c6e5:	lea    0x4714(%rip),%rdi        # 410e00 <__dso_handle+0x1238>
  40c6ec:	mov    %r12,%rsi
  40c6ef:	xor    %eax,%eax
  40c6f1:	callq  405180 <aq_printf_inner@plt>
  40c6f6:	mov    %ebx,%edi
  40c6f8:	callq  405120 <os_file_close@plt>
  40c6fd:	xor    %eax,%eax
  40c6ff:	callq  406590 <db_mdf_exit>
  40c704:	mov    0x84(%rbp),%ebp
  40c70a:	test   $0xfff,%ebp
  40c710:	jne    40c748 <mdf_degrade_get_page_size+0xf8>
  40c712:	mov    %ebx,%edi
  40c714:	callq  405120 <os_file_close@plt>
  40c719:	lea    0x21ed24(%rip),%r10        # 62b444 <file>
  40c720:	mov    (%r10),%edi
  40c723:	callq  405120 <os_file_close@plt>
  40c728:	pop    %rbx
  40c729:	mov    %ebp,%eax
  40c72b:	pop    %rbp
  40c72c:	pop    %r12
  40c72e:	retq   
  40c72f:	nop
  40c730:	test   %r8d,%r8d
  40c733:	jne    40c6e5 <mdf_degrade_get_page_size+0x95>
  40c735:	mov    0x84(%rbp),%ebp
  40c73b:	test   $0xfff,%ebp
  40c741:	je     40c712 <mdf_degrade_get_page_size+0xc2>
  40c743:	nopl   0x0(%rax,%rax,1)
  40c748:	lea    0x46f1(%rip),%rdi        # 410e40 <__dso_handle+0x1278>
  40c74f:	mov    %r12,%rsi
  40c752:	xor    %eax,%eax
  40c754:	callq  405180 <aq_printf_inner@plt>
  40c759:	mov    %ebx,%edi
  40c75b:	callq  405120 <os_file_close@plt>
  40c760:	xor    %eax,%eax
  40c762:	callq  406590 <db_mdf_exit>
  40c767:	jmp    40c712 <mdf_degrade_get_page_size+0xc2>
  40c769:	nopl   0x0(%rax)
  40c770:	lea    0x3806(%rip),%rdi        # 40ff7d <__dso_handle+0x3b5>
  40c777:	mov    %r12,%rsi
  40c77a:	xor    %eax,%eax
  40c77c:	callq  405180 <aq_printf_inner@plt>
  40c781:	xor    %eax,%eax
  40c783:	callq  406590 <db_mdf_exit>
  40c788:	mov    %r12,%rdi
  40c78b:	callq  404ef0 <os_file_open_normal@plt>
  40c790:	cmp    $0xffffffff,%eax
  40c793:	mov    %eax,%ebx
  40c795:	jne    40c695 <mdf_degrade_get_page_size+0x45>
  40c79b:	lea    0x37f2(%rip),%rdi        # 40ff94 <__dso_handle+0x3cc>
  40c7a2:	mov    %r12,%rsi
  40c7a5:	xor    %eax,%eax
  40c7a7:	callq  405180 <aq_printf_inner@plt>
  40c7ac:	xor    %eax,%eax
  40c7ae:	callq  406590 <db_mdf_exit>
  40c7b3:	jmpq   40c695 <mdf_degrade_get_page_size+0x45>
  40c7b8:	nopl   0x0(%rax,%rax,1)
  40c7c0:	lea    0x37e2(%rip),%rdi        # 40ffa9 <__dso_handle+0x3e1>
  40c7c7:	mov    %r12,%rsi
  40c7ca:	xor    %eax,%eax
  40c7cc:	callq  405180 <aq_printf_inner@plt>
  40c7d1:	mov    %ebx,%edi
  40c7d3:	callq  405120 <os_file_close@plt>
  40c7d8:	xor    %eax,%eax
  40c7da:	callq  406590 <db_mdf_exit>
  40c7df:	jmpq   40c6af <mdf_degrade_get_page_size+0x5f>
  40c7e4:	xchg   %ax,%ax
  40c7e6:	nopw   %cs:0x0(%rax,%rax,1)

000000000040c7f0 <mdf_degrade_db_init>:
  40c7f0:	push   %r13
  40c7f2:	xor    %eax,%eax
  40c7f4:	mov    %edi,%r13d
  40c7f7:	push   %r12
  40c7f9:	push   %rbp
  40c7fa:	push   %rbx
  40c7fb:	sub    $0x128,%rsp
  40c802:	callq  405510 <ctl_sys_init@plt>
  40c807:	lea    0x221a52(%rip),%rbx        # 62e260 <g_dmmdf_para>
  40c80e:	xor    %esi,%esi
  40c810:	lea    0x11c(%rbx),%rdi
  40c817:	callq  4053f0 <ctl_sys_add_file@plt>
  40c81c:	lea    0x8(%rsp),%rsi
  40c821:	lea    0x11c(%rbx),%rdi
  40c828:	xor    %edx,%edx
  40c82a:	callq  404f00 <ctl_read_from_file@plt>
  40c82f:	test   %eax,%eax
  40c831:	mov    %eax,%ebp
  40c833:	js     40c920 <mdf_degrade_db_init+0x130>
  40c839:	mov    0x8(%rsp),%r12
  40c83e:	mov    0x98(%r12),%edx
  40c846:	cmp    %r13d,%edx
  40c849:	jne    40c96d <mdf_degrade_db_init+0x17d>
  40c84f:	mov    0xc8(%r12),%rdx
  40c857:	test   %rdx,%rdx
  40c85a:	je     40c8a2 <mdf_degrade_db_init+0xb2>
  40c85c:	movzwl (%rdx),%eax
  40c85f:	mov    %rdx,%rcx
  40c862:	cmp    $0x1,%ax
  40c866:	jne    40c876 <mdf_degrade_db_init+0x86>
  40c868:	jmpq   40c8ea <mdf_degrade_db_init+0xfa>
  40c86d:	nopl   (%rax)
  40c870:	cmpw   $0x1,(%rcx)
  40c874:	je     40c8f0 <mdf_degrade_db_init+0x100>
  40c876:	mov    0x288(%rcx),%rcx
  40c87d:	test   %rcx,%rcx
  40c880:	jne    40c870 <mdf_degrade_db_init+0x80>
  40c882:	test   %ax,%ax
  40c885:	jne    40c896 <mdf_degrade_db_init+0xa6>
  40c887:	jmp    40c8d0 <mdf_degrade_db_init+0xe0>
  40c889:	nopl   0x0(%rax)
  40c890:	cmpw   $0x0,(%rdx)
  40c894:	je     40c8d0 <mdf_degrade_db_init+0xe0>
  40c896:	mov    0x288(%rdx),%rdx
  40c89d:	test   %rdx,%rdx
  40c8a0:	jne    40c890 <mdf_degrade_db_init+0xa0>
  40c8a2:	lea    0x10(%rsp),%rsi
  40c8a7:	mov    %rsi,%rdi
  40c8aa:	callq  40c650 <mdf_degrade_get_page_size>
  40c8af:	lea    0x221ebe(%rip),%r8        # 62e774 <page_size>
  40c8b6:	mov    %eax,(%r8)
  40c8b9:	xor    %eax,%eax
  40c8bb:	callq  404db0 <ctl_sys_destory@plt>
  40c8c0:	mov    %ebp,%eax
  40c8c2:	add    $0x128,%rsp
  40c8c9:	pop    %rbx
  40c8ca:	pop    %rbp
  40c8cb:	pop    %r12
  40c8cd:	pop    %r13
  40c8cf:	retq   
  40c8d0:	mov    0x258(%rdx),%rsi
  40c8d7:	lea    0x10(%rsp),%rdi
  40c8dc:	add    $0x4,%rsi
  40c8e0:	callq  405040 <strcpy@plt>
  40c8e5:	mov    %rax,%rsi
  40c8e8:	jmp    40c8a7 <mdf_degrade_db_init+0xb7>
  40c8ea:	mov    %rdx,%rcx
  40c8ed:	nopl   (%rax)
  40c8f0:	mov    0x258(%rcx),%rsi
  40c8f7:	lea    0x14(%rbx),%rdi
  40c8fb:	add    $0x4,%rsi
  40c8ff:	callq  405040 <strcpy@plt>
  40c904:	mov    0xc8(%r12),%rdx
  40c90c:	test   %rdx,%rdx
  40c90f:	je     40c8a2 <mdf_degrade_db_init+0xb2>
  40c911:	movzwl (%rdx),%eax
  40c914:	jmpq   40c882 <mdf_degrade_db_init+0x92>
  40c919:	nopl   0x0(%rax)
  40c920:	cmp    $0xfffff771,%eax
  40c925:	lea    0x11c(%rbx),%rdx
  40c92c:	je     40c950 <mdf_degrade_db_init+0x160>
  40c92e:	mov    0x21e66b(%rip),%r10        # 62afa0 <stderr@GLIBC_2.2.5>
  40c935:	lea    0x40f4(%rip),%rsi        # 410a30 <__dso_handle+0xe68>
  40c93c:	xor    %eax,%eax
  40c93e:	mov    (%r10),%rdi
  40c941:	callq  405000 <aq_fprintf_inner@plt>
  40c946:	jmpq   40c8b9 <mdf_degrade_db_init+0xc9>
  40c94b:	nopl   0x0(%rax,%rax,1)
  40c950:	mov    0x21e649(%rip),%r11        # 62afa0 <stderr@GLIBC_2.2.5>
  40c957:	lea    0x3775(%rip),%rsi        # 4100d3 <__dso_handle+0x50b>
  40c95e:	xor    %eax,%eax
  40c960:	mov    (%r11),%rdi
  40c963:	callq  405000 <aq_fprintf_inner@plt>
  40c968:	jmpq   40c8b9 <mdf_degrade_db_init+0xc9>
  40c96d:	mov    0x21e62c(%rip),%r9        # 62afa0 <stderr@GLIBC_2.2.5>
  40c974:	lea    0x45bd(%rip),%rsi        # 410f38 <__dso_handle+0x1370>
  40c97b:	mov    %r13d,%ecx
  40c97e:	xor    %eax,%eax
  40c980:	mov    (%r9),%rdi
  40c983:	callq  405000 <aq_fprintf_inner@plt>
  40c988:	xor    %eax,%eax
  40c98a:	callq  404db0 <ctl_sys_destory@plt>
  40c98f:	mov    $0xffffffff,%eax
  40c994:	jmpq   40c8c2 <mdf_degrade_db_init+0xd2>
  40c999:	nopl   0x0(%rax)

000000000040c9a0 <mdf_degrade_db_version>:
  40c9a0:	push   %r14
  40c9a2:	xor    %eax,%eax
  40c9a4:	mov    %rdi,%r14
  40c9a7:	push   %r13
  40c9a9:	mov    %esi,%r13d
  40c9ac:	push   %r12
  40c9ae:	mov    %edx,%r12d
  40c9b1:	push   %rbp
  40c9b2:	push   %rbx
  40c9b3:	sub    $0x10,%rsp
  40c9b7:	callq  405510 <ctl_sys_init@plt>
  40c9bc:	lea    0x22189d(%rip),%rbx        # 62e260 <g_dmmdf_para>
  40c9c3:	xor    %esi,%esi
  40c9c5:	lea    0x11c(%rbx),%rdi
  40c9cc:	callq  4053f0 <ctl_sys_add_file@plt>
  40c9d1:	lea    0x8(%rsp),%rsi
  40c9d6:	lea    0x11c(%rbx),%rdi
  40c9dd:	xor    %edx,%edx
  40c9df:	callq  404f00 <ctl_read_from_file@plt>
  40c9e4:	test   %eax,%eax
  40c9e6:	mov    %eax,%ebp
  40c9e8:	js     40ca48 <mdf_degrade_db_version+0xa8>
  40c9ea:	mov    0x8(%rsp),%rsi
  40c9ef:	mov    0x98(%rsi),%edx
  40c9f5:	cmp    %r13d,%edx
  40c9f8:	jne    40cac8 <mdf_degrade_db_version+0x128>
  40c9fe:	mov    %r12d,0x98(%rsi)
  40ca05:	mov    %r14,%rdi
  40ca08:	callq  4053a0 <ctl_info_flush@plt>
  40ca0d:	test   %eax,%eax
  40ca0f:	mov    %eax,%ebp
  40ca11:	js     40ca90 <mdf_degrade_db_version+0xf0>
  40ca13:	mov    0x21e426(%rip),%rax        # 62ae40 <stdout@GLIBC_2.2.5>
  40ca1a:	lea    0x453f(%rip),%rsi        # 410f60 <__dso_handle+0x1398>
  40ca21:	mov    %r12d,%edx
  40ca24:	mov    (%rax),%rdi
  40ca27:	xor    %eax,%eax
  40ca29:	callq  405000 <aq_fprintf_inner@plt>
  40ca2e:	xor    %eax,%eax
  40ca30:	callq  404db0 <ctl_sys_destory@plt>
  40ca35:	mov    %ebp,%eax
  40ca37:	add    $0x10,%rsp
  40ca3b:	pop    %rbx
  40ca3c:	pop    %rbp
  40ca3d:	pop    %r12
  40ca3f:	pop    %r13
  40ca41:	pop    %r14
  40ca43:	retq   
  40ca44:	nopl   0x0(%rax)
  40ca48:	cmp    $0xfffff771,%eax
  40ca4d:	lea    0x11c(%rbx),%rdx
  40ca54:	je     40ca70 <mdf_degrade_db_version+0xd0>
  40ca56:	mov    0x21e543(%rip),%r8        # 62afa0 <stderr@GLIBC_2.2.5>
  40ca5d:	lea    0x3fcc(%rip),%rsi        # 410a30 <__dso_handle+0xe68>
  40ca64:	xor    %eax,%eax
  40ca66:	mov    (%r8),%rdi
  40ca69:	callq  405000 <aq_fprintf_inner@plt>
  40ca6e:	jmp    40ca2e <mdf_degrade_db_version+0x8e>
  40ca70:	mov    0x21e529(%rip),%r9        # 62afa0 <stderr@GLIBC_2.2.5>
  40ca77:	lea    0x3655(%rip),%rsi        # 4100d3 <__dso_handle+0x50b>
  40ca7e:	xor    %eax,%eax
  40ca80:	mov    (%r9),%rdi
  40ca83:	callq  405000 <aq_fprintf_inner@plt>
  40ca88:	jmp    40ca2e <mdf_degrade_db_version+0x8e>
  40ca8a:	nopw   0x0(%rax,%rax,1)
  40ca90:	mov    0x21e509(%rip),%rcx        # 62afa0 <stderr@GLIBC_2.2.5>
  40ca97:	lea    0x11c(%rbx),%rdx
  40ca9e:	lea    0x364c(%rip),%rsi        # 4100f1 <__dso_handle+0x529>
  40caa5:	xor    %eax,%eax
  40caa7:	mov    (%rcx),%rdi
  40caaa:	callq  405000 <aq_fprintf_inner@plt>
  40caaf:	xor    %eax,%eax
  40cab1:	callq  404db0 <ctl_sys_destory@plt>
  40cab6:	add    $0x10,%rsp
  40caba:	mov    %ebp,%eax
  40cabc:	pop    %rbx
  40cabd:	pop    %rbp
  40cabe:	pop    %r12
  40cac0:	pop    %r13
  40cac2:	pop    %r14
  40cac4:	retq   
  40cac5:	nopl   (%rax)
  40cac8:	mov    0x21e4d1(%rip),%rdi        # 62afa0 <stderr@GLIBC_2.2.5>
  40cacf:	lea    0x4462(%rip),%rsi        # 410f38 <__dso_handle+0x1370>
  40cad6:	mov    %r13d,%ecx
  40cad9:	xor    %eax,%eax
  40cadb:	mov    (%rdi),%rdi
  40cade:	callq  405000 <aq_fprintf_inner@plt>
  40cae3:	xor    %eax,%eax
  40cae5:	callq  404db0 <ctl_sys_destory@plt>
  40caea:	mov    $0xffffffff,%eax
  40caef:	jmpq   40ca37 <mdf_degrade_db_version+0x97>
  40caf4:	xchg   %ax,%ax
  40caf6:	nopw   %cs:0x0(%rax,%rax,1)

000000000040cb00 <mdf_degrade_db>:
  40cb00:	push   %r15
  40cb02:	push   %r14
  40cb04:	push   %r13
  40cb06:	push   %r12
  40cb08:	push   %rbp
  40cb09:	push   %rbx
  40cb0a:	sub    $0x18,%rsp
  40cb0e:	lea    0x22174b(%rip),%rax        # 62e260 <g_dmmdf_para>
  40cb15:	lea    0x14(%rax),%rdi
  40cb19:	callq  405540 <.plt.got>
  40cb1e:	test   %eax,%eax
  40cb20:	je     40cdb8 <mdf_degrade_db+0x2b8>
  40cb26:	lea    0x221733(%rip),%rbx        # 62e260 <g_dmmdf_para>
  40cb2d:	lea    0x3f6c(%rip),%rcx        # 410aa0 <__dso_handle+0xed8>
  40cb34:	xor    %edx,%edx
  40cb36:	mov    $0x9d5,%r8d
  40cb3c:	mov    $0x4,%esi
  40cb41:	lea    0x14(%rbx),%rdi
  40cb45:	callq  4054e0 <os_file_open_real@plt>
  40cb4a:	lea    0x21e8f3(%rip),%rbp        # 62b444 <file>
  40cb51:	cmp    $0xffffffff,%eax
  40cb54:	mov    %eax,%edi
  40cb56:	mov    %eax,0x0(%rbp)
  40cb59:	je     40ce05 <mdf_degrade_db+0x305>
  40cb5f:	lea    0x221c0e(%rip),%r13        # 62e774 <page_size>
  40cb66:	lea    0x221e13(%rip),%rsi        # 62e980 <bufx>
  40cb6d:	lea    0x21fd14(%rip),%r8        # 62c888 <buf>
  40cb74:	mov    0x0(%r13),%ecx
  40cb78:	lea    0x1ff(%rsi),%r14
  40cb7f:	xor    %esi,%esi
  40cb81:	and    $0xfffffffffffffe00,%r14
  40cb88:	mov    %ecx,%ebx
  40cb8a:	mov    %r14,%rdx
  40cb8d:	mov    %r14,(%r8)
  40cb90:	lea    (%r14,%rbx,1),%r12
  40cb94:	callq  405350 <os_file_read_by_offset@plt>
  40cb99:	add    %r12,%rbx
  40cb9c:	test   %eax,%eax
  40cb9e:	je     40cde0 <mdf_degrade_db+0x2e0>
  40cba4:	movzwl (%r14),%r9d
  40cba8:	movzwl 0x2(%r14),%r11d
  40cbad:	lea    0x221d8c(%rip),%r10        # 62e940 <group_id>
  40cbb4:	lea    0x221ba5(%rip),%r15        # 62e760 <file_id>
  40cbbb:	mov    0x4(%r14),%eax
  40cbbf:	lea    0x321fda(%rip),%rdx        # 72eba0 <page_no>
  40cbc6:	cmp    $0x1,%r9w
  40cbcb:	mov    %r9w,(%r10)
  40cbcf:	mov    %r11d,(%r15)
  40cbd2:	mov    %eax,(%rdx)
  40cbd4:	je     40cd40 <mdf_degrade_db+0x240>
  40cbda:	lea    0x221bbf(%rip),%rsi        # 62e7a0 <fil_path>
  40cbe1:	lea    0x43a0(%rip),%rdi        # 410f88 <__dso_handle+0x13c0>
  40cbe8:	xor    %eax,%eax
  40cbea:	callq  405180 <aq_printf_inner@plt>
  40cbef:	xor    %eax,%eax
  40cbf1:	callq  406590 <db_mdf_exit>
  40cbf6:	mov    0x7c(%r14),%r15d
  40cbfa:	mov    0x0(%r13),%ecx
  40cbfe:	mov    %r12,%rdx
  40cc01:	mov    0x0(%rbp),%edi
  40cc04:	mov    %r15d,%esi
  40cc07:	imul   %ecx,%esi
  40cc0a:	callq  405350 <os_file_read_by_offset@plt>
  40cc0f:	test   %eax,%eax
  40cc11:	je     40cd90 <mdf_degrade_db+0x290>
  40cc17:	movzwl (%r12),%esi
  40cc1c:	lea    0x221d1d(%rip),%r8        # 62e940 <group_id>
  40cc23:	mov    0x4(%r12),%r9d
  40cc28:	lea    0x321f71(%rip),%rdi        # 72eba0 <page_no>
  40cc2f:	cmp    $0x1,%si
  40cc33:	mov    %si,(%r8)
  40cc37:	mov    %r9d,(%rdi)
  40cc3a:	je     40cd60 <mdf_degrade_db+0x260>
  40cc40:	lea    0x221b59(%rip),%rsi        # 62e7a0 <fil_path>
  40cc47:	lea    0x433a(%rip),%rdi        # 410f88 <__dso_handle+0x13c0>
  40cc4e:	xor    %eax,%eax
  40cc50:	callq  405180 <aq_printf_inner@plt>
  40cc55:	xor    %eax,%eax
  40cc57:	callq  406590 <db_mdf_exit>
  40cc5c:	lea    0x2215fd(%rip),%r10        # 62e260 <g_dmmdf_para>
  40cc63:	xor    %r15d,%r15d
  40cc66:	movl   $0x0,0x4(%rsp)
  40cc6e:	add    $0x14,%r10
  40cc72:	mov    %r10,0x8(%rsp)
  40cc77:	jmp    40cc9e <mdf_degrade_db+0x19e>
  40cc79:	nopl   0x0(%rax)
  40cc80:	mov    0x79e(%rbx),%r11d
  40cc87:	test   %r11d,%r11d
  40cc8a:	je     40cc94 <mdf_degrade_db+0x194>
  40cc8c:	movl   $0x1,0x4(%rsp)
  40cc94:	add    $0x6,%r15
  40cc98:	cmp    $0x60,%r15
  40cc9c:	je     40cce0 <mdf_degrade_db+0x1e0>
  40cc9e:	mov    0x0(%r13),%ecx
  40cca2:	mov    0x0(%rbp),%edi
  40cca5:	mov    %rbx,%rdx
  40cca8:	mov    %ecx,%esi
  40ccaa:	imul   0x740(%r12,%r15,1),%esi
  40ccb3:	callq  405350 <os_file_read_by_offset@plt>
  40ccb8:	test   %eax,%eax
  40ccba:	jne    40cc80 <mdf_degrade_db+0x180>
  40ccbc:	mov    0x8(%rsp),%rsi
  40ccc1:	lea    0x32e1(%rip),%rdi        # 40ffa9 <__dso_handle+0x3e1>
  40ccc8:	xor    %eax,%eax
  40ccca:	callq  405180 <aq_printf_inner@plt>
  40cccf:	xor    %eax,%eax
  40ccd1:	callq  406590 <db_mdf_exit>
  40ccd6:	jmp    40cc80 <mdf_degrade_db+0x180>
  40ccd8:	nopl   0x0(%rax,%rax,1)
  40cce0:	mov    0x4(%rsp),%ebx
  40cce4:	mov    0x0(%r13),%ecx
  40cce8:	mov    %r14,%rdx
  40cceb:	mov    0x0(%rbp),%edi
  40ccee:	xor    %esi,%esi
  40ccf0:	mov    %ebx,0x80(%r14)
  40ccf7:	callq  404ee0 <os_file_write_by_offset@plt>
  40ccfc:	test   %eax,%eax
  40ccfe:	lea    0x22155b(%rip),%r14        # 62e260 <g_dmmdf_para>
  40cd05:	je     40cd78 <mdf_degrade_db+0x278>
  40cd07:	mov    0x4(%rsp),%esi
  40cd0b:	lea    0x14(%r14),%rdx
  40cd0f:	lea    0x42da(%rip),%rdi        # 410ff0 <__dso_handle+0x1428>
  40cd16:	xor    %eax,%eax
  40cd18:	callq  405180 <aq_printf_inner@plt>
  40cd1d:	mov    0x0(%rbp),%edi
  40cd20:	callq  405120 <os_file_close@plt>
  40cd25:	add    $0x18,%rsp
  40cd29:	xor    %eax,%eax
  40cd2b:	pop    %rbx
  40cd2c:	pop    %rbp
  40cd2d:	pop    %r12
  40cd2f:	pop    %r13
  40cd31:	pop    %r14
  40cd33:	pop    %r15
  40cd35:	retq   
  40cd36:	nopw   %cs:0x0(%rax,%rax,1)
  40cd40:	test   %r11d,%r11d
  40cd43:	jne    40cbda <mdf_degrade_db+0xda>
  40cd49:	test   %eax,%eax
  40cd4b:	je     40cbf6 <mdf_degrade_db+0xf6>
  40cd51:	jmpq   40cbda <mdf_degrade_db+0xda>
  40cd56:	nopw   %cs:0x0(%rax,%rax,1)
  40cd60:	cmp    %r9d,%r15d
  40cd63:	jne    40cc40 <mdf_degrade_db+0x140>
  40cd69:	nopl   0x0(%rax)
  40cd70:	jmpq   40cc5c <mdf_degrade_db+0x15c>
  40cd75:	nopl   (%rax)
  40cd78:	lea    0x14(%r14),%rsi
  40cd7c:	lea    0x4245(%rip),%rdi        # 410fc8 <__dso_handle+0x1400>
  40cd83:	xor    %eax,%eax
  40cd85:	callq  405180 <aq_printf_inner@plt>
  40cd8a:	jmp    40cd1d <mdf_degrade_db+0x21d>
  40cd8c:	nopl   0x0(%rax)
  40cd90:	lea    0x2214c9(%rip),%rcx        # 62e260 <g_dmmdf_para>
  40cd97:	lea    0x320b(%rip),%rdi        # 40ffa9 <__dso_handle+0x3e1>
  40cd9e:	xor    %eax,%eax
  40cda0:	lea    0x14(%rcx),%rsi
  40cda4:	callq  405180 <aq_printf_inner@plt>
  40cda9:	xor    %eax,%eax
  40cdab:	callq  406590 <db_mdf_exit>
  40cdb0:	jmpq   40cc17 <mdf_degrade_db+0x117>
  40cdb5:	nopl   (%rax)
  40cdb8:	lea    0x2214a1(%rip),%rdx        # 62e260 <g_dmmdf_para>
  40cdbf:	lea    0x31b7(%rip),%rdi        # 40ff7d <__dso_handle+0x3b5>
  40cdc6:	xor    %eax,%eax
  40cdc8:	lea    0x14(%rdx),%rsi
  40cdcc:	callq  405180 <aq_printf_inner@plt>
  40cdd1:	xor    %eax,%eax
  40cdd3:	callq  406590 <db_mdf_exit>
  40cdd8:	jmpq   40cb26 <mdf_degrade_db+0x26>
  40cddd:	nopl   (%rax)
  40cde0:	lea    0x221479(%rip),%rdi        # 62e260 <g_dmmdf_para>
  40cde7:	xor    %eax,%eax
  40cde9:	lea    0x14(%rdi),%rsi
  40cded:	lea    0x31b5(%rip),%rdi        # 40ffa9 <__dso_handle+0x3e1>
  40cdf4:	callq  405180 <aq_printf_inner@plt>
  40cdf9:	xor    %eax,%eax
  40cdfb:	callq  406590 <db_mdf_exit>
  40ce00:	jmpq   40cba4 <mdf_degrade_db+0xa4>
  40ce05:	lea    0x221454(%rip),%rcx        # 62e260 <g_dmmdf_para>
  40ce0c:	lea    0x3181(%rip),%rdi        # 40ff94 <__dso_handle+0x3cc>
  40ce13:	xor    %eax,%eax
  40ce15:	lea    0x14(%rcx),%rsi
  40ce19:	callq  405180 <aq_printf_inner@plt>
  40ce1e:	xor    %eax,%eax
  40ce20:	callq  406590 <db_mdf_exit>
  40ce25:	mov    0x0(%rbp),%edi
  40ce28:	jmpq   40cb5f <mdf_degrade_db+0x5f>
  40ce2d:	nopl   (%rax)

000000000040ce30 <mdf_para_check>:
  40ce30:	sub    $0x8,%rsp
  40ce34:	lea    0x221425(%rip),%rax        # 62e260 <g_dmmdf_para>
  40ce3b:	mov    (%rax),%edx
  40ce3d:	test   %edx,%edx
  40ce3f:	jne    40ce78 <mdf_para_check+0x48>
  40ce41:	mov    0x4(%rax),%ecx
  40ce44:	sub    $0x1,%ecx
  40ce47:	cmp    $0x5,%ecx
  40ce4a:	ja     40ce58 <mdf_para_check+0x28>
  40ce4c:	add    $0x8,%rsp
  40ce50:	retq   
  40ce51:	nopl   0x0(%rax)
  40ce58:	lea    0x3558(%rip),%rdi        # 4103b7 <__dso_handle+0x7ef>
  40ce5f:	xor    %eax,%eax
  40ce61:	callq  405180 <aq_printf_inner@plt>
  40ce66:	xor    %eax,%eax
  40ce68:	callq  40c600 <db_dbf_help_info>
  40ce6d:	xor    %eax,%eax
  40ce6f:	add    $0x8,%rsp
  40ce73:	jmpq   406590 <db_mdf_exit>
  40ce78:	xor    %eax,%eax
  40ce7a:	callq  40c600 <db_dbf_help_info>
  40ce7f:	xor    %edi,%edi
  40ce81:	callq  405390 <_exit@plt>
  40ce86:	nopw   %cs:0x0(%rax,%rax,1)

000000000040ce90 <mdf_global_sema_free_low>:
  40ce90:	movzbl %dil,%edi
  40ce94:	lea    0x21fa05(%rip),%rax        # 62c8a0 <global_mdf_sema>
  40ce9b:	imul   $0x198,%rdi,%rdi
  40cea2:	add    %rax,%rdi
  40cea5:	jmpq   405380 <os_sema2_free@plt>
  40ceaa:	nopw   0x0(%rax,%rax,1)

000000000040ceb0 <mdf_global_sema_free>:
  40ceb0:	sub    $0x8,%rsp
  40ceb4:	xor    %edi,%edi
  40ceb6:	callq  40ce90 <mdf_global_sema_free_low>
  40cebb:	mov    $0x1,%edi
  40cec0:	callq  40ce90 <mdf_global_sema_free_low>
  40cec5:	mov    $0x2,%edi
  40ceca:	callq  40ce90 <mdf_global_sema_free_low>
  40cecf:	mov    $0x3,%edi
  40ced4:	callq  40ce90 <mdf_global_sema_free_low>
  40ced9:	mov    $0x4,%edi
  40cede:	callq  40ce90 <mdf_global_sema_free_low>
  40cee3:	mov    $0x5,%edi
  40cee8:	callq  40ce90 <mdf_global_sema_free_low>
  40ceed:	mov    $0x6,%edi
  40cef2:	callq  40ce90 <mdf_global_sema_free_low>
  40cef7:	mov    $0x7,%edi
  40cefc:	callq  40ce90 <mdf_global_sema_free_low>
  40cf01:	mov    $0x8,%edi
  40cf06:	callq  40ce90 <mdf_global_sema_free_low>
  40cf0b:	mov    $0x9,%edi
  40cf10:	callq  40ce90 <mdf_global_sema_free_low>
  40cf15:	mov    $0xa,%edi
  40cf1a:	callq  40ce90 <mdf_global_sema_free_low>
  40cf1f:	mov    $0xb,%edi
  40cf24:	callq  40ce90 <mdf_global_sema_free_low>
  40cf29:	mov    $0xc,%edi
  40cf2e:	callq  40ce90 <mdf_global_sema_free_low>
  40cf33:	mov    $0xd,%edi
  40cf38:	callq  40ce90 <mdf_global_sema_free_low>
  40cf3d:	mov    $0xe,%edi
  40cf42:	callq  40ce90 <mdf_global_sema_free_low>
  40cf47:	mov    $0xf,%edi
  40cf4c:	callq  40ce90 <mdf_global_sema_free_low>
  40cf51:	add    $0x8,%rsp
  40cf55:	retq   
  40cf56:	nopw   %cs:0x0(%rax,%rax,1)

000000000040cf60 <mdf_check_all_ep_host_is_same>:
  40cf60:	push   %r15
  40cf62:	push   %r14
  40cf64:	mov    %r9,%r14
  40cf67:	push   %r13
  40cf69:	mov    %rcx,%r13
  40cf6c:	push   %r12
  40cf6e:	mov    %r8,%r12
  40cf71:	push   %rbp
  40cf72:	mov    %rdx,%rbp
  40cf75:	push   %rbx
  40cf76:	mov    %rsi,%rbx
  40cf79:	mov    $0x9,%esi
  40cf7e:	sub    $0x548,%rsp
  40cf85:	mov    0x588(%rsp),%rax
  40cf8d:	movl   $0x0,(%rax)
  40cf93:	callq  405170 <ini_get_str_value@plt>
  40cf98:	xor    %ecx,%ecx
  40cf9a:	xor    %edx,%edx
  40cf9c:	mov    %rbx,%r8
  40cf9f:	mov    %rax,%rsi
  40cfa2:	mov    $0x4,%edi
  40cfa7:	callq  404e10 <dcr3_dll_get_group_seq_by_type@plt>
  40cfac:	test   %eax,%eax
  40cfae:	js     40d050 <mdf_check_all_ep_host_is_same+0xf0>
  40cfb4:	movzwl (%rbx),%edi
  40cfb7:	mov    0x580(%rsp),%r9
  40cfbf:	mov    %r12,%r8
  40cfc2:	movl   $0x1,(%rsp)
  40cfc9:	mov    %r14,%rcx
  40cfcc:	mov    %r13,%rdx
  40cfcf:	mov    %rbp,%rsi
  40cfd2:	callq  405530 <dcr3_dll_group_get_ok_ep_arr_ex@plt>
  40cfd7:	test   %eax,%eax
  40cfd9:	js     40d050 <mdf_check_all_ep_host_is_same+0xf0>
  40cfdb:	xor    %ebx,%ebx
  40cfdd:	cmpb   $0x0,0x0(%rbp)
  40cfe1:	lea    0xa0(%rsp),%r13
  40cfe9:	movb   $0x0,0x10(%rsp)
  40cfee:	lea    0x10(%rsp),%r14
  40cff3:	lea    0x85(%r13),%r15
  40cffa:	je     40d03b <mdf_check_all_ep_host_is_same+0xdb>
  40cffc:	nopl   0x0(%rax)
  40d000:	movzwl %bx,%edx
  40d003:	mov    $0x3,%edi
  40d008:	movzbl (%r12,%rdx,1),%esi
  40d00d:	mov    %r13,%rdx
  40d010:	callq  4051a0 <dcr3_dll_get_ep_info_by_type@plt>
  40d015:	test   %eax,%eax
  40d017:	js     40d050 <mdf_check_all_ep_host_is_same+0xf0>
  40d019:	cmpb   $0x0,0x10(%rsp)
  40d01e:	je     40d068 <mdf_check_all_ep_host_is_same+0x108>
  40d020:	mov    %r15,%rsi
  40d023:	mov    %r14,%rdi
  40d026:	callq  4050f0 <strcasecmp@plt>
  40d02b:	test   %eax,%eax
  40d02d:	jne    40d098 <mdf_check_all_ep_host_is_same+0x138>
  40d02f:	movzbl 0x0(%rbp),%ecx
  40d033:	add    $0x1,%ebx
  40d036:	cmp    %bx,%cx
  40d039:	ja     40d000 <mdf_check_all_ep_host_is_same+0xa0>
  40d03b:	mov    0x588(%rsp),%r8
  40d043:	xor    %eax,%eax
  40d045:	movl   $0x1,(%r8)
  40d04c:	nopl   0x0(%rax)
  40d050:	add    $0x548,%rsp
  40d057:	pop    %rbx
  40d058:	pop    %rbp
  40d059:	pop    %r12
  40d05b:	pop    %r13
  40d05d:	pop    %r14
  40d05f:	pop    %r15
  40d061:	retq   
  40d062:	nopw   0x0(%rax,%rax,1)
  40d068:	mov    %r14,%rdi
  40d06b:	mov    $0x80,%edx
  40d070:	mov    %r15,%rsi
  40d073:	callq  404eb0 <strncpy@plt>
  40d078:	movzbl 0x0(%rbp),%edi
  40d07c:	add    $0x1,%ebx
  40d07f:	movb   $0x0,0x90(%rsp)
  40d087:	cmp    %bx,%di
  40d08a:	ja     40d000 <mdf_check_all_ep_host_is_same+0xa0>
  40d090:	jmp    40d03b <mdf_check_all_ep_host_is_same+0xdb>
  40d092:	nopw   0x0(%rax,%rax,1)
  40d098:	mov    0x588(%rsp),%rsi
  40d0a0:	xor    %eax,%eax
  40d0a2:	movl   $0x0,(%rsi)
  40d0a8:	jmp    40d050 <mdf_check_all_ep_host_is_same+0xf0>
  40d0aa:	nopw   0x0(%rax,%rax,1)

000000000040d0b0 <mdf_check_ep_is_active>:
  40d0b0:	push   %r14
  40d0b2:	push   %r13
  40d0b4:	mov    %edx,%r13d
  40d0b7:	push   %r12
  40d0b9:	mov    %esi,%r12d
  40d0bc:	mov    $0x292,%esi
  40d0c1:	push   %rbp
  40d0c2:	push   %rbx
  40d0c3:	mov    %rdi,%rbx
  40d0c6:	sub    $0x3030,%rsp
  40d0cd:	callq  404f90 <ini_get_value2@plt>
  40d0d2:	cmp    $0x1,%eax
  40d0d5:	jbe    40d190 <mdf_check_ep_is_active+0xe0>
  40d0db:	lea    0x10(%rsp),%rbp
  40d0e0:	xor    %eax,%eax
  40d0e2:	callq  404ec0 <dmdcr_cfg_get_dcr_path@plt>
  40d0e7:	mov    $0x1001,%edx
  40d0ec:	mov    %rax,%rdi
  40d0ef:	mov    %rax,%r14
  40d0f2:	mov    %rbp,%rsi
  40d0f5:	xor    %eax,%eax
  40d0f7:	callq  405520 <realpath_inner@plt>
  40d0fc:	test   %eax,%eax
  40d0fe:	je     40d22d <mdf_check_ep_is_active+0x17d>
  40d104:	mov    %rbx,%rdi
  40d107:	mov    $0x3,%esi
  40d10c:	lea    0x1020(%rsp),%rbx
  40d114:	movb   $0x0,0x1010(%rsp)
  40d11c:	callq  405170 <ini_get_str_value@plt>
  40d121:	lea    0x319e(%rip),%rcx        # 4102c6 <__dso_handle+0x6fe>
  40d128:	lea    0x300f(%rip),%rsi        # 41013e <__dso_handle+0x576>
  40d12f:	mov    %rax,%rdx
  40d132:	mov    %rbp,%r8
  40d135:	mov    %rbx,%rdi
  40d138:	xor    %eax,%eax
  40d13a:	callq  404d40 <sprintf@plt>
  40d13f:	movzbl %r12b,%esi
  40d143:	lea    0x21f756(%rip),%r8        # 62c8a0 <global_mdf_sema>
  40d14a:	lea    0xc(%rsp),%rcx
  40d14f:	imul   $0x198,%rsi,%rdi
  40d156:	movzbl %r13b,%edx
  40d15a:	mov    %rbx,%rsi
  40d15d:	add    %r8,%rdi
  40d160:	callq  405400 <os_sema2_create@plt>
  40d165:	xor    %r9d,%r9d
  40d168:	test   %eax,%eax
  40d16a:	jne    40d17a <mdf_check_ep_is_active+0xca>
  40d16c:	mov    0xc(%rsp),%edx
  40d170:	test   %edx,%edx
  40d172:	je     40d1f3 <mdf_check_ep_is_active+0x143>
  40d174:	mov    $0xffffff79,%r9d
  40d17a:	add    $0x3030,%rsp
  40d181:	mov    %r9d,%eax
  40d184:	pop    %rbx
  40d185:	pop    %rbp
  40d186:	pop    %r12
  40d188:	pop    %r13
  40d18a:	pop    %r14
  40d18c:	retq   
  40d18d:	nopl   (%rax)
  40d190:	mov    $0x3,%esi
  40d195:	mov    %rbx,%rdi
  40d198:	callq  405170 <ini_get_str_value@plt>
  40d19d:	cmpb   $0x2b,(%rax)
  40d1a0:	mov    %rax,%rbp
  40d1a3:	je     40d200 <mdf_check_ep_is_active+0x150>
  40d1a5:	lea    0x1020(%rsp),%r14
  40d1ad:	mov    %rax,%rsi
  40d1b0:	mov    %r14,%rdi
  40d1b3:	callq  405040 <strcpy@plt>
  40d1b8:	movzbl %r12b,%edi
  40d1bc:	lea    0x21f6dd(%rip),%rax        # 62c8a0 <global_mdf_sema>
  40d1c3:	lea    0xc(%rsp),%rcx
  40d1c8:	imul   $0x198,%rdi,%rdi
  40d1cf:	movzbl %r13b,%edx
  40d1d3:	mov    %r14,%rsi
  40d1d6:	add    %rax,%rdi
  40d1d9:	callq  405400 <os_sema2_create@plt>
  40d1de:	xor    %r9d,%r9d
  40d1e1:	test   %eax,%eax
  40d1e3:	jne    40d17a <mdf_check_ep_is_active+0xca>
  40d1e5:	mov    0xc(%rsp),%ecx
  40d1e9:	mov    $0xffffff79,%r9d
  40d1ef:	test   %ecx,%ecx
  40d1f1:	jne    40d17a <mdf_check_ep_is_active+0xca>
  40d1f3:	mov    $0xffffff77,%r9d
  40d1f9:	jmpq   40d17a <mdf_check_ep_is_active+0xca>
  40d1fe:	xchg   %ax,%ax
  40d200:	mov    %rbx,%rdi
  40d203:	mov    $0x126,%esi
  40d208:	lea    0x1020(%rsp),%r14
  40d210:	callq  404f90 <ini_get_value2@plt>
  40d215:	lea    0x31c3(%rip),%rsi        # 4103df <__dso_handle+0x817>
  40d21c:	mov    %eax,%ecx
  40d21e:	mov    %rbp,%rdx
  40d221:	mov    %r14,%rdi
  40d224:	xor    %eax,%eax
  40d226:	callq  404d40 <sprintf@plt>
  40d22b:	jmp    40d1b8 <mdf_check_ep_is_active+0x108>
  40d22d:	lea    0x3196(%rip),%rsi        # 4103ca <__dso_handle+0x802>
  40d234:	mov    %r14,%rdx
  40d237:	mov    $0x2,%edi
  40d23c:	callq  405210 <elog_report_ex@plt>
  40d241:	mov    $0xfffff69f,%r9d
  40d247:	jmpq   40d17a <mdf_check_ep_is_active+0xca>
  40d24c:	nopl   0x0(%rax)

000000000040d250 <mdf_inst_is_active>:
  40d250:	push   %r14
  40d252:	mov    $0x9,%esi
  40d257:	push   %r13
  40d259:	mov    %rdi,%r13
  40d25c:	push   %r12
  40d25e:	push   %rbp
  40d25f:	push   %rbx
  40d260:	sub    $0x560,%rsp
  40d267:	movl   $0x0,0x14(%rsp)
  40d26f:	callq  405170 <ini_get_str_value@plt>
  40d274:	lea    0x3da5(%rip),%rdi        # 411020 <__dso_handle+0x1458>
  40d27b:	mov    %rax,%rsi
  40d27e:	xor    %eax,%eax
  40d280:	callq  405180 <aq_printf_inner@plt>
  40d285:	mov    $0x292,%esi
  40d28a:	mov    %r13,%rdi
  40d28d:	callq  404f90 <ini_get_value2@plt>
  40d292:	cmp    $0x1,%eax
  40d295:	jbe    40d5a0 <mdf_inst_is_active+0x350>
  40d29b:	lea    0x1c(%rsp),%rax
  40d2a0:	lea    0x20(%rsp),%r14
  40d2a5:	lea    0x40(%rsp),%rbp
  40d2aa:	lea    0x11(%rsp),%rcx
  40d2af:	lea    0x10(%rsp),%rdx
  40d2b4:	lea    0x12(%rsp),%rsi
  40d2b9:	lea    0x30(%rsp),%r9
  40d2be:	mov    %rax,0x8(%rsp)
  40d2c3:	mov    %rbp,(%rsp)
  40d2c7:	mov    %r14,%r8
  40d2ca:	mov    %r13,%rdi
  40d2cd:	callq  40cf60 <mdf_check_all_ep_host_is_same>
  40d2d2:	test   %eax,%eax
  40d2d4:	mov    %eax,0x14(%rsp)
  40d2d8:	js     40d5e0 <mdf_inst_is_active+0x390>
  40d2de:	cmpl   $0x1,0x1c(%rsp)
  40d2e3:	je     40d400 <mdf_inst_is_active+0x1b0>
  40d2e9:	lea    0x50(%rsp),%rbx
  40d2ee:	mov    %rbx,%rdi
  40d2f1:	callq  4052a0 <dcr3_dll_get_vtd_path@plt>
  40d2f6:	test   %eax,%eax
  40d2f8:	mov    %eax,0x14(%rsp)
  40d2fc:	js     40d5e0 <mdf_inst_is_active+0x390>
  40d302:	xor    %r9d,%r9d
  40d305:	xor    %r8d,%r8d
  40d308:	mov    $0xffff,%ecx
  40d30d:	mov    $0xffff,%edx
  40d312:	mov    $0x1,%esi
  40d317:	mov    %rbx,%rdi
  40d31a:	callq  404f70 <vtd3_sys_open@plt>
  40d31f:	test   %eax,%eax
  40d321:	mov    %eax,0x14(%rsp)
  40d325:	js     40d621 <mdf_inst_is_active+0x3d1>
  40d32b:	cmpb   $0x0,0x10(%rsp)
  40d330:	je     40d580 <mdf_inst_is_active+0x330>
  40d336:	xor    %ebx,%ebx
  40d338:	mov    0x21db01(%rip),%r14        # 62ae40 <stdout@GLIBC_2.2.5>
  40d33f:	lea    0x14(%rsp),%r13
  40d344:	jmp    40d369 <mdf_inst_is_active+0x119>
  40d346:	nopw   %cs:0x0(%rax,%rax,1)
  40d350:	mov    0x14(%rsp),%edi
  40d354:	test   %edi,%edi
  40d356:	js     40d3b3 <mdf_inst_is_active+0x163>
  40d358:	movzbl 0x10(%rsp),%ecx
  40d35d:	add    $0x1,%ebx
  40d360:	cmp    %bx,%cx
  40d363:	jbe    40d580 <mdf_inst_is_active+0x330>
  40d369:	movzwl %bx,%edx
  40d36c:	mov    %rbp,%rsi
  40d36f:	movzbl 0x20(%rsp,%rdx,1),%edi
  40d374:	callq  405080 <dcr3_dll_get_ep_seqno_by_dcr_seqno@plt>
  40d379:	mov    (%r14),%rdi
  40d37c:	movzbl %al,%r12d
  40d380:	lea    0x3074(%rip),%rsi        # 4103fb <__dso_handle+0x833>
  40d387:	mov    %r12d,%edx
  40d38a:	xor    %eax,%eax
  40d38c:	callq  405000 <aq_fprintf_inner@plt>
  40d391:	movzwl 0x12(%rsp),%esi
  40d396:	mov    %r13,%rdx
  40d399:	mov    %r12d,%edi
  40d39c:	callq  405300 <vtd3_check_self_started@plt>
  40d3a1:	cmp    $0x1,%eax
  40d3a4:	jne    40d350 <mdf_inst_is_active+0x100>
  40d3a6:	movl   $0xffffd120,0x14(%rsp)
  40d3ae:	mov    $0xffffd120,%edi
  40d3b3:	lea    0x160(%rsp),%rbp
  40d3bb:	lea    0x18(%rsp),%rsi
  40d3c0:	xor    %ecx,%ecx
  40d3c2:	mov    %rbp,%rdx
  40d3c5:	xor    %eax,%eax
  40d3c7:	callq  4051e0 <dmerr_get_err_desc@plt>
  40d3cc:	lea    0x3012(%rip),%rdi        # 4103e5 <__dso_handle+0x81d>
  40d3d3:	mov    %rbp,%rsi
  40d3d6:	xor    %eax,%eax
  40d3d8:	callq  405180 <aq_printf_inner@plt>
  40d3dd:	xor    %eax,%eax
  40d3df:	callq  404e60 <vtd3_sys_close@plt>
  40d3e4:	add    $0x560,%rsp
  40d3eb:	mov    $0x1,%eax
  40d3f0:	pop    %rbx
  40d3f1:	pop    %rbp
  40d3f2:	pop    %r12
  40d3f4:	pop    %r13
  40d3f6:	pop    %r14
  40d3f8:	retq   
  40d3f9:	nopl   0x0(%rax)
  40d400:	cmpb   $0x0,0x10(%rsp)
  40d405:	je     40d587 <mdf_inst_is_active+0x337>
  40d40b:	xor    %ebx,%ebx
  40d40d:	jmp    40d421 <mdf_inst_is_active+0x1d1>
  40d40f:	nop
  40d410:	movzbl 0x10(%rsp),%esi
  40d415:	add    $0x1,%ebx
  40d418:	cmp    %bx,%si
  40d41b:	jbe    40d587 <mdf_inst_is_active+0x337>
  40d421:	movzwl %bx,%r12d
  40d425:	mov    %rbp,%rsi
  40d428:	movzbl 0x20(%rsp,%r12,1),%edi
  40d42e:	callq  405080 <dcr3_dll_get_ep_seqno_by_dcr_seqno@plt>
  40d433:	movzbl 0x20(%rsp,%r12,1),%edx
  40d439:	movzbl %al,%esi
  40d43c:	mov    %r13,%rdi
  40d43f:	callq  40d0b0 <mdf_check_ep_is_active>
  40d444:	test   %eax,%eax
  40d446:	mov    %eax,0x14(%rsp)
  40d44a:	jns    40d410 <mdf_inst_is_active+0x1c0>
  40d44c:	test   %bx,%bx
  40d44f:	je     40d63a <mdf_inst_is_active+0x3ea>
  40d455:	sub    $0x1,%ebx
  40d458:	lea    0x1(%r14),%r12
  40d45c:	movzwl %bx,%ebx
  40d45f:	lea    (%r12,%rbx,1),%r13
  40d463:	and    $0x3,%ebx
  40d466:	je     40d51a <mdf_inst_is_active+0x2ca>
  40d46c:	movzbl (%r14),%edi
  40d470:	mov    %rbp,%rsi
  40d473:	mov    %r12,%r14
  40d476:	add    $0x1,%r12
  40d47a:	callq  405080 <dcr3_dll_get_ep_seqno_by_dcr_seqno@plt>
  40d47f:	movzbl %al,%edi
  40d482:	callq  40ce90 <mdf_global_sema_free_low>
  40d487:	cmp    $0x1,%rbx
  40d48b:	je     40d51a <mdf_inst_is_active+0x2ca>
  40d491:	cmp    $0x2,%rbx
  40d495:	je     40d4b2 <mdf_inst_is_active+0x262>
  40d497:	movzbl (%r14),%edi
  40d49b:	mov    %rbp,%rsi
  40d49e:	mov    %r12,%r14
  40d4a1:	add    $0x1,%r12
  40d4a5:	callq  405080 <dcr3_dll_get_ep_seqno_by_dcr_seqno@plt>
  40d4aa:	movzbl %al,%edi
  40d4ad:	callq  40ce90 <mdf_global_sema_free_low>
  40d4b2:	movzbl (%r14),%edi
  40d4b6:	mov    %rbp,%rsi
  40d4b9:	mov    %r12,%r14
  40d4bc:	add    $0x1,%r12
  40d4c0:	callq  405080 <dcr3_dll_get_ep_seqno_by_dcr_seqno@plt>
  40d4c5:	movzbl %al,%edi
  40d4c8:	callq  40ce90 <mdf_global_sema_free_low>
  40d4cd:	jmp    40d51a <mdf_inst_is_active+0x2ca>
  40d4cf:	nop
  40d4d0:	movzbl (%r12),%edi
  40d4d5:	mov    %rbp,%rsi
  40d4d8:	lea    0x3(%r12),%r14
  40d4dd:	add    $0x4,%r12
  40d4e1:	callq  405080 <dcr3_dll_get_ep_seqno_by_dcr_seqno@plt>
  40d4e6:	movzbl %al,%edi
  40d4e9:	callq  40ce90 <mdf_global_sema_free_low>
  40d4ee:	movzbl -0x3(%r12),%edi
  40d4f4:	mov    %rbp,%rsi
  40d4f7:	callq  405080 <dcr3_dll_get_ep_seqno_by_dcr_seqno@plt>
  40d4fc:	movzbl %al,%edi
  40d4ff:	callq  40ce90 <mdf_global_sema_free_low>
  40d504:	movzbl -0x2(%r12),%edi
  40d50a:	mov    %rbp,%rsi
  40d50d:	callq  405080 <dcr3_dll_get_ep_seqno_by_dcr_seqno@plt>
  40d512:	movzbl %al,%edi
  40d515:	callq  40ce90 <mdf_global_sema_free_low>
  40d51a:	movzbl (%r14),%edi
  40d51e:	mov    %rbp,%rsi
  40d521:	callq  405080 <dcr3_dll_get_ep_seqno_by_dcr_seqno@plt>
  40d526:	movzbl %al,%edi
  40d529:	callq  40ce90 <mdf_global_sema_free_low>
  40d52e:	cmp    %r13,%r12
  40d531:	jne    40d4d0 <mdf_inst_is_active+0x280>
  40d533:	mov    0x14(%rsp),%edi
  40d537:	lea    0x160(%rsp),%rbp
  40d53f:	lea    0x18(%rsp),%rsi
  40d544:	xor    %ecx,%ecx
  40d546:	mov    %rbp,%rdx
  40d549:	xor    %eax,%eax
  40d54b:	callq  4051e0 <dmerr_get_err_desc@plt>
  40d550:	lea    0x2e8e(%rip),%rdi        # 4103e5 <__dso_handle+0x81d>
  40d557:	mov    %rbp,%rsi
  40d55a:	xor    %eax,%eax
  40d55c:	callq  405180 <aq_printf_inner@plt>
  40d561:	add    $0x560,%rsp
  40d568:	mov    $0x1,%eax
  40d56d:	pop    %rbx
  40d56e:	pop    %rbp
  40d56f:	pop    %r12
  40d571:	pop    %r13
  40d573:	pop    %r14
  40d575:	retq   
  40d576:	nopw   %cs:0x0(%rax,%rax,1)
  40d580:	xor    %eax,%eax
  40d582:	callq  404e60 <vtd3_sys_close@plt>
  40d587:	xor    %eax,%eax
  40d589:	add    $0x560,%rsp
  40d590:	pop    %rbx
  40d591:	pop    %rbp
  40d592:	pop    %r12
  40d594:	pop    %r13
  40d596:	pop    %r14
  40d598:	retq   
  40d599:	nopl   0x0(%rax)
  40d5a0:	xor    %edx,%edx
  40d5a2:	xor    %esi,%esi
  40d5a4:	mov    %r13,%rdi
  40d5a7:	callq  40d0b0 <mdf_check_ep_is_active>
  40d5ac:	cmp    $0xffffff77,%eax
  40d5b1:	mov    %eax,0x14(%rsp)
  40d5b5:	je     40d5f9 <mdf_inst_is_active+0x3a9>
  40d5b7:	test   %eax,%eax
  40d5b9:	jns    40d587 <mdf_inst_is_active+0x337>
  40d5bb:	mov    0x21d9de(%rip),%rdi        # 62afa0 <stderr@GLIBC_2.2.5>
  40d5c2:	lea    0x3ae7(%rip),%rsi        # 4110b0 <__dso_handle+0x14e8>
  40d5c9:	mov    %eax,%edx
  40d5cb:	xor    %eax,%eax
  40d5cd:	mov    (%rdi),%rdi
  40d5d0:	callq  405000 <aq_fprintf_inner@plt>
  40d5d5:	mov    $0x1,%eax
  40d5da:	jmp    40d589 <mdf_inst_is_active+0x339>
  40d5dc:	nopl   0x0(%rax)
  40d5e0:	lea    0x160(%rsp),%rbp
  40d5e8:	lea    0x18(%rsp),%rsi
  40d5ed:	xor    %ecx,%ecx
  40d5ef:	mov    %eax,%edi
  40d5f1:	mov    %rbp,%rdx
  40d5f4:	jmpq   40d549 <mdf_inst_is_active+0x2f9>
  40d5f9:	mov    $0x9,%esi
  40d5fe:	mov    %r13,%rdi
  40d601:	callq  405170 <ini_get_str_value@plt>
  40d606:	lea    0x3a43(%rip),%rdi        # 411050 <__dso_handle+0x1488>
  40d60d:	mov    %rax,%rsi
  40d610:	xor    %eax,%eax
  40d612:	callq  405180 <aq_printf_inner@plt>
  40d617:	mov    $0x1,%eax
  40d61c:	jmpq   40d589 <mdf_inst_is_active+0x339>
  40d621:	lea    0x160(%rsp),%rbp
  40d629:	lea    0x18(%rsp),%rsi
  40d62e:	xor    %ecx,%ecx
  40d630:	mov    %eax,%edi
  40d632:	mov    %rbp,%rdx
  40d635:	jmpq   40d3c5 <mdf_inst_is_active+0x175>
  40d63a:	mov    %eax,%edi
  40d63c:	jmpq   40d537 <mdf_inst_is_active+0x2e7>
  40d641:	nopl   0x0(%rax,%rax,1)
  40d646:	nopw   %cs:0x0(%rax,%rax,1)

000000000040d650 <mdf_dmini_init>:
  40d650:	push   %rbp
  40d651:	mov    %rsi,%rbp
  40d654:	push   %rbx
  40d655:	mov    %rdi,%rbx
  40d658:	sub    $0x18,%rsp
  40d65c:	callq  4052d0 <ini_read_info_low@plt>
  40d661:	test   %eax,%eax
  40d663:	js     40d776 <mdf_dmini_init+0x126>
  40d669:	lea    0x8(%rsp),%rdi
  40d66e:	xor    %esi,%esi
  40d670:	callq  404e00 <ctl_info_get_low@plt>
  40d675:	test   %eax,%eax
  40d677:	mov    %eax,%ebp
  40d679:	js     40d710 <mdf_dmini_init+0xc0>
  40d67f:	mov    0x8(%rsp),%rax
  40d684:	mov    $0x292,%edi
  40d689:	mov    0xd8(%rax),%esi
  40d68f:	callq  4054a0 <ini_set_value@plt>
  40d694:	xor    %esi,%esi
  40d696:	mov    $0x291,%edi
  40d69b:	callq  4054a0 <ini_set_value@plt>
  40d6a0:	mov    0x8(%rsp),%rdi
  40d6a5:	callq  404ff0 <ctl_info_destory@plt>
  40d6aa:	mov    $0x2000,%esi
  40d6af:	mov    $0x26f,%edi
  40d6b4:	callq  4054a0 <ini_set_value@plt>
  40d6b9:	xor    %esi,%esi
  40d6bb:	mov    %rbx,%rdi
  40d6be:	callq  404e30 <pinfo_gen_fil_system@plt>
  40d6c3:	test   %eax,%eax
  40d6c5:	mov    %eax,%ebp
  40d6c7:	js     40d730 <mdf_dmini_init+0xe0>
  40d6c9:	xor    %eax,%eax
  40d6cb:	callq  405190 <fil_sys_get_db@plt>
  40d6d0:	xor    %esi,%esi
  40d6d2:	mov    $0x293,%edi
  40d6d7:	callq  4054a0 <ini_set_value@plt>
  40d6dc:	mov    $0xffffffffffffffff,%rcx
  40d6e3:	xor    %esi,%esi
  40d6e5:	mov    %rbx,%rdi
  40d6e8:	mov    %rcx,%rdx
  40d6eb:	callq  4053b0 <redo_init_rlog@plt>
  40d6f0:	test   %eax,%eax
  40d6f2:	mov    %eax,%ebp
  40d6f4:	mov    %rbx,%rdi
  40d6f7:	js     40d758 <mdf_dmini_init+0x108>
  40d6f9:	callq  40d250 <mdf_inst_is_active>
  40d6fe:	cmp    $0x1,%eax
  40d701:	je     40d791 <mdf_dmini_init+0x141>
  40d707:	xor    %eax,%eax
  40d709:	add    $0x18,%rsp
  40d70d:	pop    %rbx
  40d70e:	pop    %rbp
  40d70f:	retq   
  40d710:	lea    0x39c1(%rip),%rdi        # 4110d8 <__dso_handle+0x1510>
  40d717:	mov    %eax,%esi
  40d719:	xor    %eax,%eax
  40d71b:	callq  405180 <aq_printf_inner@plt>
  40d720:	add    $0x18,%rsp
  40d724:	mov    %ebp,%eax
  40d726:	pop    %rbx
  40d727:	pop    %rbp
  40d728:	retq   
  40d729:	nopl   0x0(%rax)
  40d730:	mov    %rbx,%rdi
  40d733:	callq  405200 <fil_sys_destroy@plt>
  40d738:	lea    0x39b9(%rip),%rdi        # 4110f8 <__dso_handle+0x1530>
  40d73f:	mov    %ebp,%esi
  40d741:	xor    %eax,%eax
  40d743:	callq  405180 <aq_printf_inner@plt>
  40d748:	add    $0x18,%rsp
  40d74c:	mov    %ebp,%eax
  40d74e:	pop    %rbx
  40d74f:	pop    %rbp
  40d750:	retq   
  40d751:	nopl   0x0(%rax)
  40d758:	callq  405200 <fil_sys_destroy@plt>
  40d75d:	lea    0x39bc(%rip),%rdi        # 411120 <__dso_handle+0x1558>
  40d764:	mov    %ebp,%esi
  40d766:	xor    %eax,%eax
  40d768:	callq  405180 <aq_printf_inner@plt>
  40d76d:	add    $0x18,%rsp
  40d771:	mov    %ebp,%eax
  40d773:	pop    %rbx
  40d774:	pop    %rbp
  40d775:	retq   
  40d776:	lea    0x2c97(%rip),%rdi        # 410414 <__dso_handle+0x84c>
  40d77d:	mov    %rbp,%rsi
  40d780:	xor    %eax,%eax
  40d782:	callq  405180 <aq_printf_inner@plt>
  40d787:	mov    $0xffffffff,%eax
  40d78c:	jmpq   40d709 <mdf_dmini_init+0xb9>
  40d791:	mov    %rbx,%rdi
  40d794:	callq  4052f0 <redo_deinit_rlog@plt>
  40d799:	mov    %rbx,%rdi
  40d79c:	callq  405200 <fil_sys_destroy@plt>
  40d7a1:	mov    $0xffffffff,%eax
  40d7a6:	jmpq   40d709 <mdf_dmini_init+0xb9>
  40d7ab:	nopl   0x0(%rax,%rax,1)

000000000040d7b0 <rlog_check_status>:
  40d7b0:	push   %r14
  40d7b2:	push   %r13
  40d7b4:	mov    %rdi,%r13
  40d7b7:	push   %r12
  40d7b9:	mov    %rsi,%r12
  40d7bc:	push   %rbp
  40d7bd:	push   %rbx
  40d7be:	sub    $0x1300,%rsp
  40d7c5:	test   %rsi,%rsi
  40d7c8:	je     40d890 <rlog_check_status+0xe0>
  40d7ce:	movl   $0x0,(%rsi)
  40d7d4:	callq  405540 <.plt.got>
  40d7d9:	test   %eax,%eax
  40d7db:	je     40da00 <rlog_check_status+0x250>
  40d7e1:	mov    %r13,%rdi
  40d7e4:	callq  404ef0 <os_file_open_normal@plt>
  40d7e9:	cmp    $0xffffffff,%eax
  40d7ec:	mov    %eax,%ebp
  40d7ee:	je     40da2f <rlog_check_status+0x27f>
  40d7f4:	lea    0x2ff(%rsp),%rbx
  40d7fc:	xor    %eax,%eax
  40d7fe:	mov    $0x200,%ecx
  40d803:	xor    %esi,%esi
  40d805:	and    $0xfffffffffffffe00,%rbx
  40d80c:	mov    %rbx,%rdi
  40d80f:	mov    %rbx,%rdx
  40d812:	rep stos %rax,%es:(%rdi)
  40d815:	mov    %ebp,%edi
  40d817:	mov    $0x1000,%cx
  40d81b:	callq  405350 <os_file_read_by_offset@plt>
  40d820:	test   %eax,%eax
  40d822:	je     40da20 <rlog_check_status+0x270>
  40d828:	mov    %rbx,%rdi
  40d82b:	callq  405480 <rfil_hdr_get_filid@plt>
  40d830:	mov    %rbx,%rdi
  40d833:	mov    %eax,%r14d
  40d836:	callq  4051c0 <rfil_hdr_get_status@plt>
  40d83b:	test   %r14w,%r14w
  40d83f:	sete   %dl
  40d842:	cmp    $0x1,%eax
  40d845:	jne    40d908 <rlog_check_status+0x158>
  40d84b:	test   %dl,%dl
  40d84d:	jne    40d870 <rlog_check_status+0xc0>
  40d84f:	mov    %ebp,%edi
  40d851:	callq  405120 <os_file_close@plt>
  40d856:	xor    %eax,%eax
  40d858:	add    $0x1300,%rsp
  40d85f:	pop    %rbx
  40d860:	pop    %rbp
  40d861:	pop    %r12
  40d863:	pop    %r13
  40d865:	pop    %r14
  40d867:	retq   
  40d868:	nopl   0x0(%rax,%rax,1)
  40d870:	mov    %rbx,%rdi
  40d873:	callq  405140 <rfil_hdr_get_n_apply_ep@plt>
  40d878:	cmp    $0x1,%al
  40d87a:	jbe    40d938 <rlog_check_status+0x188>
  40d880:	movl   $0x1,(%r12)
  40d888:	jmp    40d84f <rlog_check_status+0x9f>
  40d88a:	nopw   0x0(%rax,%rax,1)
  40d890:	callq  405540 <.plt.got>
  40d895:	test   %eax,%eax
  40d897:	je     40da00 <rlog_check_status+0x250>
  40d89d:	mov    %r13,%rdi
  40d8a0:	callq  404ef0 <os_file_open_normal@plt>
  40d8a5:	cmp    $0xffffffff,%eax
  40d8a8:	mov    %eax,%ebp
  40d8aa:	je     40da2f <rlog_check_status+0x27f>
  40d8b0:	lea    0x2ff(%rsp),%rbx
  40d8b8:	mov    %r12,%rax
  40d8bb:	mov    $0x200,%ecx
  40d8c0:	xor    %esi,%esi
  40d8c2:	and    $0xfffffffffffffe00,%rbx
  40d8c9:	mov    %rbx,%rdi
  40d8cc:	mov    %rbx,%rdx
  40d8cf:	rep stos %rax,%es:(%rdi)
  40d8d2:	mov    %ebp,%edi
  40d8d4:	mov    $0x1000,%cx
  40d8d8:	callq  405350 <os_file_read_by_offset@plt>
  40d8dd:	test   %eax,%eax
  40d8df:	je     40da20 <rlog_check_status+0x270>
  40d8e5:	mov    %rbx,%rdi
  40d8e8:	callq  405480 <rfil_hdr_get_filid@plt>
  40d8ed:	mov    %rbx,%rdi
  40d8f0:	mov    %eax,%r14d
  40d8f3:	callq  4051c0 <rfil_hdr_get_status@plt>
  40d8f8:	test   %r14w,%r14w
  40d8fc:	sete   %dl
  40d8ff:	cmp    $0x1,%eax
  40d902:	je     40d84f <rlog_check_status+0x9f>
  40d908:	test   %dl,%dl
  40d90a:	je     40d84f <rlog_check_status+0x9f>
  40d910:	lea    0x3831(%rip),%rdi        # 411148 <__dso_handle+0x1580>
  40d917:	mov    %r13,%rsi
  40d91a:	xor    %eax,%eax
  40d91c:	callq  405180 <aq_printf_inner@plt>
  40d921:	mov    %ebp,%edi
  40d923:	callq  405120 <os_file_close@plt>
  40d928:	mov    $0xffffffff,%eax
  40d92d:	jmpq   40d858 <rlog_check_status+0xa8>
  40d932:	nopw   0x0(%rax,%rax,1)
  40d938:	lea    0x80(%rsp),%rdx
  40d940:	mov    %rsp,%rsi
  40d943:	mov    %rbx,%rdi
  40d946:	callq  405250 <rfil_hdr_get_apply_lsn_arr@plt>
  40d94b:	xor    %ecx,%ecx
  40d94d:	cmpq   $0x0,(%rsp)
  40d952:	setne  %cl
  40d955:	cmpq   $0x1,0x8(%rsp)
  40d95b:	sbb    $0xffff,%cx
  40d95f:	cmpq   $0x1,0x10(%rsp)
  40d965:	sbb    $0xffff,%cx
  40d969:	cmpq   $0x1,0x18(%rsp)
  40d96f:	sbb    $0xffff,%cx
  40d973:	cmpq   $0x1,0x20(%rsp)
  40d979:	sbb    $0xffff,%cx
  40d97d:	cmpq   $0x1,0x28(%rsp)
  40d983:	sbb    $0xffff,%cx
  40d987:	cmpq   $0x1,0x30(%rsp)
  40d98d:	sbb    $0xffff,%cx
  40d991:	cmpq   $0x1,0x38(%rsp)
  40d997:	sbb    $0xffff,%cx
  40d99b:	cmpq   $0x1,0x40(%rsp)
  40d9a1:	sbb    $0xffff,%cx
  40d9a5:	cmpq   $0x1,0x48(%rsp)
  40d9ab:	sbb    $0xffff,%cx
  40d9af:	cmpq   $0x1,0x50(%rsp)
  40d9b5:	sbb    $0xffff,%cx
  40d9b9:	cmpq   $0x1,0x58(%rsp)
  40d9bf:	sbb    $0xffff,%cx
  40d9c3:	cmpq   $0x1,0x60(%rsp)
  40d9c9:	sbb    $0xffff,%cx
  40d9cd:	cmpq   $0x1,0x68(%rsp)
  40d9d3:	sbb    $0xffff,%cx
  40d9d7:	cmpq   $0x1,0x70(%rsp)
  40d9dd:	sbb    $0xffff,%cx
  40d9e1:	cmpq   $0x1,0x78(%rsp)
  40d9e7:	sbb    $0xffff,%cx
  40d9eb:	cmp    $0x1,%cx
  40d9ef:	ja     40d880 <rlog_check_status+0xd0>
  40d9f5:	jmpq   40d84f <rlog_check_status+0x9f>
  40d9fa:	nopw   0x0(%rax,%rax,1)
  40da00:	lea    0x2576(%rip),%rdi        # 40ff7d <__dso_handle+0x3b5>
  40da07:	mov    %r13,%rsi
  40da0a:	xor    %eax,%eax
  40da0c:	callq  405180 <aq_printf_inner@plt>
  40da11:	mov    $0xffffffff,%eax
  40da16:	jmpq   40d858 <rlog_check_status+0xa8>
  40da1b:	nopl   0x0(%rax,%rax,1)
  40da20:	mov    %r13,%rsi
  40da23:	lea    0x257f(%rip),%rdi        # 40ffa9 <__dso_handle+0x3e1>
  40da2a:	jmpq   40d91a <rlog_check_status+0x16a>
  40da2f:	lea    0x255e(%rip),%rdi        # 40ff94 <__dso_handle+0x3cc>
  40da36:	mov    %r13,%rsi
  40da39:	xor    %eax,%eax
  40da3b:	callq  405180 <aq_printf_inner@plt>
  40da40:	mov    $0xffffffff,%eax
  40da45:	jmpq   40d858 <rlog_check_status+0xa8>
  40da4a:	nopw   0x0(%rax,%rax,1)

000000000040da50 <mdf_check_svr_shtd_normal>:
  40da50:	push   %r12
  40da52:	xor    %eax,%eax
  40da54:	mov    %esi,%r12d
  40da57:	push   %rbp
  40da58:	mov    %rdi,%rbp
  40da5b:	push   %rbx
  40da5c:	mov    %edx,%ebx
  40da5e:	sub    $0x10,%rsp
  40da62:	callq  4087e0 <mdf_check_dsc_all_ep_is_ok>
  40da67:	test   %eax,%eax
  40da69:	je     40db38 <mdf_check_svr_shtd_normal+0xe8>
  40da6f:	cmp    $0x1,%ebx
  40da72:	je     40dad6 <mdf_check_svr_shtd_normal+0x86>
  40da74:	mov    0xc8(%rbp),%rbp
  40da7b:	test   %rbp,%rbp
  40da7e:	jne    40da94 <mdf_check_svr_shtd_normal+0x44>
  40da80:	jmp    40daf4 <mdf_check_svr_shtd_normal+0xa4>
  40da82:	nopw   0x0(%rax,%rax,1)
  40da88:	mov    0x288(%rbp),%rbp
  40da8f:	test   %rbp,%rbp
  40da92:	je     40daf4 <mdf_check_svr_shtd_normal+0xa4>
  40da94:	cmpw   $0x2,0x0(%rbp)
  40da99:	jne    40da88 <mdf_check_svr_shtd_normal+0x38>
  40da9b:	mov    0x258(%rbp),%r12
  40daa2:	test   %r12,%r12
  40daa5:	jne    40dabd <mdf_check_svr_shtd_normal+0x6d>
  40daa7:	jmp    40da88 <mdf_check_svr_shtd_normal+0x38>
  40daa9:	nopl   0x0(%rax)
  40dab0:	mov    0x248(%r12),%r12
  40dab8:	test   %r12,%r12
  40dabb:	je     40da88 <mdf_check_svr_shtd_normal+0x38>
  40dabd:	lea    0x4(%r12),%rdi
  40dac2:	xor    %esi,%esi
  40dac4:	callq  40d7b0 <rlog_check_status>
  40dac9:	test   %eax,%eax
  40dacb:	jns    40dab0 <mdf_check_svr_shtd_normal+0x60>
  40dacd:	add    $0x10,%rsp
  40dad1:	pop    %rbx
  40dad2:	pop    %rbp
  40dad3:	pop    %r12
  40dad5:	retq   
  40dad6:	lea    0xc(%rsp),%rdx
  40dadb:	mov    %r12d,%esi
  40dade:	mov    %rbp,%rdi
  40dae1:	callq  4054d0 <pseg_check_all_ep_status@plt>
  40dae6:	test   %eax,%eax
  40dae8:	mov    %eax,%ebx
  40daea:	js     40db3f <mdf_check_svr_shtd_normal+0xef>
  40daec:	mov    0xc(%rsp),%eax
  40daf0:	test   %eax,%eax
  40daf2:	je     40daff <mdf_check_svr_shtd_normal+0xaf>
  40daf4:	add    $0x10,%rsp
  40daf8:	xor    %eax,%eax
  40dafa:	pop    %rbx
  40dafb:	pop    %rbp
  40dafc:	pop    %r12
  40dafe:	retq   
  40daff:	mov    0x21d49a(%rip),%rdx        # 62afa0 <stderr@GLIBC_2.2.5>
  40db06:	lea    0x3743(%rip),%rsi        # 411250 <__dso_handle+0x1688>
  40db0d:	xor    %eax,%eax
  40db0f:	mov    (%rdx),%rdi
  40db12:	callq  405000 <aq_fprintf_inner@plt>
  40db17:	lea    0x3732(%rip),%rsi        # 411250 <__dso_handle+0x1688>
  40db1e:	xor    %eax,%eax
  40db20:	mov    $0x4,%edi
  40db25:	callq  405210 <elog_report_ex@plt>
  40db2a:	mov    $0xffffff75,%eax
  40db2f:	jmp    40dacd <mdf_check_svr_shtd_normal+0x7d>
  40db31:	nopl   0x0(%rax)
  40db38:	mov    $0xffffffff,%eax
  40db3d:	jmp    40dacd <mdf_check_svr_shtd_normal+0x7d>
  40db3f:	lea    0x36aa(%rip),%rsi        # 4111f0 <__dso_handle+0x1628>
  40db46:	mov    %eax,%edx
  40db48:	mov    $0x4,%edi
  40db4d:	xor    %eax,%eax
  40db4f:	callq  405210 <elog_report_ex@plt>
  40db54:	mov    0x21d445(%rip),%rcx        # 62afa0 <stderr@GLIBC_2.2.5>
  40db5b:	lea    0x368e(%rip),%rsi        # 4111f0 <__dso_handle+0x1628>
  40db62:	mov    %ebx,%edx
  40db64:	xor    %eax,%eax
  40db66:	mov    (%rcx),%rdi
  40db69:	callq  405000 <aq_fprintf_inner@plt>
  40db6e:	mov    %ebx,%eax
  40db70:	jmpq   40dacd <mdf_check_svr_shtd_normal+0x7d>
  40db75:	nop
  40db76:	nopw   %cs:0x0(%rax,%rax,1)

000000000040db80 <mdf_degrade_system_page>:
  40db80:	push   %r15
  40db82:	xor    %edx,%edx
  40db84:	push   %r14
  40db86:	mov    %rdi,%r14
  40db89:	push   %r13
  40db8b:	push   %r12
  40db8d:	push   %rbp
  40db8e:	push   %rbx
  40db8f:	sub    $0x238,%rsp
  40db96:	mov    %esi,0x8(%rsp)
  40db9a:	xor    %esi,%esi
  40db9c:	callq  4050e0 <ctl_find_file_by_id@plt>
  40dba1:	test   %rax,%rax
  40dba4:	mov    %rax,%rbx
  40dba7:	je     40df6d <mdf_degrade_system_page+0x3ed>
  40dbad:	lea    0x10(%rsp),%r12
  40dbb2:	lea    0x4(%rax),%rsi
  40dbb6:	mov    %r12,%rdi
  40dbb9:	callq  405040 <strcpy@plt>
  40dbbe:	lea    0x120(%rsp),%rax
  40dbc6:	lea    0x105(%rbx),%rsi
  40dbcd:	mov    %rax,%rdi
  40dbd0:	mov    %rax,(%rsp)
  40dbd4:	callq  405040 <strcpy@plt>
  40dbd9:	mov    %r12,%rdi
  40dbdc:	callq  405540 <.plt.got>
  40dbe1:	test   %eax,%eax
  40dbe3:	je     40de00 <mdf_degrade_system_page+0x280>
  40dbe9:	mov    %r12,%rdi
  40dbec:	callq  404ef0 <os_file_open_normal@plt>
  40dbf1:	cmp    $0xffffffff,%eax
  40dbf4:	mov    %eax,%ebx
  40dbf6:	je     40df32 <mdf_degrade_system_page+0x3b2>
  40dbfc:	lea    0x220d7d(%rip),%rdx        # 62e980 <bufx>
  40dc03:	lea    0x21ec7e(%rip),%r15        # 62c888 <buf>
  40dc0a:	xor    %esi,%esi
  40dc0c:	mov    $0x100000,%ecx
  40dc11:	mov    %eax,%edi
  40dc13:	lea    0x1ff(%rdx),%rdx
  40dc1a:	and    $0xfffffffffffffe00,%rdx
  40dc21:	mov    %rdx,(%r15)
  40dc24:	callq  405350 <os_file_read_by_offset@plt>
  40dc29:	test   %eax,%eax
  40dc2b:	je     40dec8 <mdf_degrade_system_page+0x348>
  40dc31:	mov    (%r15),%rdx
  40dc34:	mov    0x84(%rdx),%ebp
  40dc3a:	test   $0xfff,%ebp
  40dc40:	jne    40de40 <mdf_degrade_system_page+0x2c0>
  40dc46:	lea    0x0(,%rbp,4),%r13d
  40dc4e:	mov    %ebp,%ecx
  40dc50:	mov    %ebx,%edi
  40dc52:	mov    %r13,%rsi
  40dc55:	callq  405350 <os_file_read_by_offset@plt>
  40dc5a:	test   %eax,%eax
  40dc5c:	je     40dec8 <mdf_degrade_system_page+0x348>
  40dc62:	mov    (%r15),%r15
  40dc65:	lea    0x220cd4(%rip),%rsi        # 62e940 <group_id>
  40dc6c:	lea    0x220aed(%rip),%r8        # 62e760 <file_id>
  40dc73:	lea    0x320f26(%rip),%r10        # 72eba0 <page_no>
  40dc7a:	movzwl (%r15),%ecx
  40dc7e:	movzwl 0x2(%r15),%edi
  40dc83:	cmpb   $0x1,0x3d5(%r15)
  40dc8b:	mov    0x4(%r15),%r9d
  40dc8f:	mov    %cx,(%rsi)
  40dc92:	mov    %edi,(%r8)
  40dc95:	mov    %r9d,(%r10)
  40dc98:	je     40dfa2 <mdf_degrade_system_page+0x422>
  40dc9e:	movzbl 0x949(%r15),%r11d
  40dca6:	lea    -0x1(%r11),%eax
  40dcaa:	cmp    $0x1,%al
  40dcac:	ja     40ddc0 <mdf_degrade_system_page+0x240>
  40dcb2:	mov    0x8(%rsp),%edx
  40dcb6:	mov    %r14,%rdi
  40dcb9:	mov    %ebp,%esi
  40dcbb:	mov    %r11d,0xc(%rsp)
  40dcc0:	callq  40da50 <mdf_check_svr_shtd_normal>
  40dcc5:	test   %eax,%eax
  40dcc7:	mov    0xc(%rsp),%r14d
  40dccc:	js     40dfc1 <mdf_degrade_system_page+0x441>
  40dcd2:	cmp    $0x2,%r14b
  40dcd6:	je     40ddb0 <mdf_degrade_system_page+0x230>
  40dcdc:	cmpb   $0x0,0x204(%r15)
  40dce4:	jne    40dd90 <mdf_degrade_system_page+0x210>
  40dcea:	mov    %ebp,%ecx
  40dcec:	mov    %r15,%rdx
  40dcef:	mov    %r13,%rsi
  40dcf2:	mov    %ebx,%edi
  40dcf4:	callq  404ee0 <os_file_write_by_offset@plt>
  40dcf9:	test   %eax,%eax
  40dcfb:	je     40de80 <mdf_degrade_system_page+0x300>
  40dd01:	mov    %ebx,%edi
  40dd03:	callq  405130 <os_file_flush@plt>
  40dd08:	mov    %ebx,%edi
  40dd0a:	callq  405120 <os_file_close@plt>
  40dd0f:	mov    (%rsp),%rdi
  40dd13:	callq  404ef0 <os_file_open_normal@plt>
  40dd18:	cmp    $0xffffffff,%eax
  40dd1b:	mov    %eax,%ebx
  40dd1d:	je     40dd44 <mdf_degrade_system_page+0x1c4>
  40dd1f:	mov    %ebp,%ecx
  40dd21:	mov    %r15,%rdx
  40dd24:	mov    %r13,%rsi
  40dd27:	mov    %eax,%edi
  40dd29:	callq  404ee0 <os_file_write_by_offset@plt>
  40dd2e:	test   %eax,%eax
  40dd30:	je     40df10 <mdf_degrade_system_page+0x390>
  40dd36:	mov    %ebx,%edi
  40dd38:	callq  405130 <os_file_flush@plt>
  40dd3d:	mov    %ebx,%edi
  40dd3f:	callq  405120 <os_file_close@plt>
  40dd44:	lea    0x26f5(%rip),%rsi        # 410440 <__dso_handle+0x878>
  40dd4b:	mov    %r12,%rdx
  40dd4e:	mov    $0x2,%edi
  40dd53:	xor    %eax,%eax
  40dd55:	callq  405210 <elog_report_ex@plt>
  40dd5a:	mov    %r12,%rdx
  40dd5d:	mov    0x21d0dc(%rip),%r12        # 62ae40 <stdout@GLIBC_2.2.5>
  40dd64:	lea    0x26d5(%rip),%rsi        # 410440 <__dso_handle+0x878>
  40dd6b:	xor    %eax,%eax
  40dd6d:	mov    (%r12),%rdi
  40dd71:	callq  405000 <aq_fprintf_inner@plt>
  40dd76:	xor    %eax,%eax
  40dd78:	add    $0x238,%rsp
  40dd7f:	pop    %rbx
  40dd80:	pop    %rbp
  40dd81:	pop    %r12
  40dd83:	pop    %r13
  40dd85:	pop    %r14
  40dd87:	pop    %r15
  40dd89:	retq   
  40dd8a:	nopw   0x0(%rax,%rax,1)
  40dd90:	mov    %ebp,%edx
  40dd92:	mov    $0x1,%esi
  40dd97:	mov    %r15,%rdi
  40dd9a:	callq  404de0 <os_file_gen_page_checksum@plt>
  40dd9f:	mov    %eax,0x18(%r15)
  40dda3:	jmpq   40dcea <mdf_degrade_system_page+0x16a>
  40dda8:	nopl   0x0(%rax,%rax,1)
  40ddb0:	movb   $0x1,0x949(%r15)
  40ddb8:	jmpq   40dcdc <mdf_degrade_system_page+0x15c>
  40ddbd:	nopl   (%rax)
  40ddc0:	lea    0x35f9(%rip),%rsi        # 4113c0 <__dso_handle+0x17f8>
  40ddc7:	mov    $0x4,%edi
  40ddcc:	xor    %eax,%eax
  40ddce:	callq  405210 <elog_report_ex@plt>
  40ddd3:	lea    0x35e6(%rip),%rsi        # 4113c0 <__dso_handle+0x17f8>
  40ddda:	mov    0x21d05f(%rip),%rdx        # 62ae40 <stdout@GLIBC_2.2.5>
  40dde1:	xor    %eax,%eax
  40dde3:	mov    (%rdx),%rdi
  40dde6:	callq  405000 <aq_fprintf_inner@plt>
  40ddeb:	mov    %ebx,%edi
  40dded:	callq  405120 <os_file_close@plt>
  40ddf2:	mov    $0xffffffff,%eax
  40ddf7:	jmpq   40dd78 <mdf_degrade_system_page+0x1f8>
  40ddfc:	nopl   0x0(%rax)
  40de00:	lea    0x2176(%rip),%rsi        # 40ff7d <__dso_handle+0x3b5>
  40de07:	mov    %r12,%rdx
  40de0a:	mov    $0x4,%edi
  40de0f:	callq  405210 <elog_report_ex@plt>
  40de14:	mov    0x21d185(%rip),%rdi        # 62afa0 <stderr@GLIBC_2.2.5>
  40de1b:	lea    0x215b(%rip),%rsi        # 40ff7d <__dso_handle+0x3b5>
  40de22:	mov    %r12,%rdx
  40de25:	xor    %eax,%eax
  40de27:	mov    (%rdi),%rdi
  40de2a:	callq  405000 <aq_fprintf_inner@plt>
  40de2f:	mov    $0xffffff84,%eax
  40de34:	jmpq   40dd78 <mdf_degrade_system_page+0x1f8>
  40de39:	nopl   0x0(%rax)
  40de40:	lea    0x34e9(%rip),%rsi        # 411330 <__dso_handle+0x1768>
  40de47:	mov    %r12,%rcx
  40de4a:	mov    %ebp,%edx
  40de4c:	mov    $0x4,%edi
  40de51:	xor    %eax,%eax
  40de53:	callq  405210 <elog_report_ex@plt>
  40de58:	lea    0x34d1(%rip),%rdi        # 411330 <__dso_handle+0x1768>
  40de5f:	mov    %r12,%rdx
  40de62:	mov    %ebp,%esi
  40de64:	xor    %eax,%eax
  40de66:	callq  405180 <aq_printf_inner@plt>
  40de6b:	mov    %ebx,%edi
  40de6d:	callq  405120 <os_file_close@plt>
  40de72:	mov    $0xffffffff,%eax
  40de77:	jmpq   40dd78 <mdf_degrade_system_page+0x1f8>
  40de7c:	nopl   0x0(%rax)
  40de80:	lea    0x25d3(%rip),%rsi        # 41045a <__dso_handle+0x892>
  40de87:	mov    %r12,%rdx
  40de8a:	mov    $0x4,%edi
  40de8f:	xor    %eax,%eax
  40de91:	callq  405210 <elog_report_ex@plt>
  40de96:	mov    %r12,%rdx
  40de99:	mov    0x21cfa0(%rip),%r13        # 62ae40 <stdout@GLIBC_2.2.5>
  40dea0:	lea    0x25b3(%rip),%rsi        # 41045a <__dso_handle+0x892>
  40dea7:	xor    %eax,%eax
  40dea9:	mov    0x0(%r13),%rdi
  40dead:	callq  405000 <aq_fprintf_inner@plt>
  40deb2:	mov    %ebx,%edi
  40deb4:	callq  405120 <os_file_close@plt>
  40deb9:	mov    $0xffffee3c,%eax
  40debe:	jmpq   40dd78 <mdf_degrade_system_page+0x1f8>
  40dec3:	nopl   0x0(%rax,%rax,1)
  40dec8:	lea    0x2545(%rip),%rsi        # 410414 <__dso_handle+0x84c>
  40decf:	mov    %r12,%rdx
  40ded2:	mov    $0x4,%edi
  40ded7:	callq  405210 <elog_report_ex@plt>
  40dedc:	mov    0x21d0bd(%rip),%r15        # 62afa0 <stderr@GLIBC_2.2.5>
  40dee3:	lea    0x252a(%rip),%rsi        # 410414 <__dso_handle+0x84c>
  40deea:	mov    %r12,%rdx
  40deed:	xor    %eax,%eax
  40deef:	mov    (%r15),%rdi
  40def2:	callq  405000 <aq_fprintf_inner@plt>
  40def7:	mov    %ebx,%edi
  40def9:	callq  405120 <os_file_close@plt>
  40defe:	mov    $0xffffffff,%eax
  40df03:	jmpq   40dd78 <mdf_degrade_system_page+0x1f8>
  40df08:	nopl   0x0(%rax,%rax,1)
  40df10:	mov    (%rsp),%rbp
  40df14:	lea    0x253f(%rip),%rsi        # 41045a <__dso_handle+0x892>
  40df1b:	mov    $0x4,%edi
  40df20:	xor    %eax,%eax
  40df22:	mov    %rbp,%rdx
  40df25:	callq  405210 <elog_report_ex@plt>
  40df2a:	mov    %rbp,%rdx
  40df2d:	jmpq   40de99 <mdf_degrade_system_page+0x319>
  40df32:	lea    0x24f1(%rip),%rsi        # 41042a <__dso_handle+0x862>
  40df39:	mov    %r12,%rdx
  40df3c:	mov    $0x4,%edi
  40df41:	xor    %eax,%eax
  40df43:	callq  405210 <elog_report_ex@plt>
  40df48:	mov    0x21d051(%rip),%rcx        # 62afa0 <stderr@GLIBC_2.2.5>
  40df4f:	lea    0x24d4(%rip),%rsi        # 41042a <__dso_handle+0x862>
  40df56:	mov    %r12,%rdx
  40df59:	xor    %eax,%eax
  40df5b:	mov    (%rcx),%rdi
  40df5e:	callq  405000 <aq_fprintf_inner@plt>
  40df63:	mov    $0xffffee3e,%eax
  40df68:	jmpq   40dd78 <mdf_degrade_system_page+0x1f8>
  40df6d:	lea    0x338c(%rip),%rsi        # 411300 <__dso_handle+0x1738>
  40df74:	mov    $0x4,%edi
  40df79:	xor    %eax,%eax
  40df7b:	callq  405210 <elog_report_ex@plt>
  40df80:	mov    0x21d019(%rip),%r8        # 62afa0 <stderr@GLIBC_2.2.5>
  40df87:	lea    0x3372(%rip),%rsi        # 411300 <__dso_handle+0x1738>
  40df8e:	xor    %eax,%eax
  40df90:	mov    (%r8),%rdi
  40df93:	callq  405000 <aq_fprintf_inner@plt>
  40df98:	mov    $0xffffff84,%eax
  40df9d:	jmpq   40dd78 <mdf_degrade_system_page+0x1f8>
  40dfa2:	lea    0x33bf(%rip),%rsi        # 411368 <__dso_handle+0x17a0>
  40dfa9:	mov    $0x4,%edi
  40dfae:	xor    %eax,%eax
  40dfb0:	callq  405210 <elog_report_ex@plt>
  40dfb5:	lea    0x33ac(%rip),%rsi        # 411368 <__dso_handle+0x17a0>
  40dfbc:	jmpq   40ddda <mdf_degrade_system_page+0x25a>
  40dfc1:	lea    0x3440(%rip),%rsi        # 411408 <__dso_handle+0x1840>
  40dfc8:	mov    $0x4,%edi
  40dfcd:	xor    %eax,%eax
  40dfcf:	callq  405210 <elog_report_ex@plt>
  40dfd4:	lea    0x342d(%rip),%rsi        # 411408 <__dso_handle+0x1840>
  40dfdb:	jmpq   40ddda <mdf_degrade_system_page+0x25a>

000000000040dfe0 <mdf_get_ctl_info>:
  40dfe0:	push   %r14
  40dfe2:	xor    %eax,%eax
  40dfe4:	mov    %rdi,%r14
  40dfe7:	push   %r13
  40dfe9:	mov    %rcx,%r13
  40dfec:	push   %r12
  40dfee:	push   %rbp
  40dfef:	mov    %rsi,%rbp
  40dff2:	push   %rbx
  40dff3:	movq   $0x0,(%rsi)
  40dffa:	mov    %rdx,%rbx
  40dffd:	movb   $0x0,(%rdx)
  40e000:	movl   $0x0,(%rcx)
  40e006:	callq  4050d0 <mpp_cfg_sys_mutex_create@plt>
  40e00b:	lea    0x22078e(%rip),%rsi        # 62e7a0 <fil_path>
  40e012:	mov    %r14,%rdi
  40e015:	callq  4052d0 <ini_read_info_low@plt>
  40e01a:	mov    %eax,%r12d
  40e01d:	xor    %eax,%eax
  40e01f:	test   %r12d,%r12d
  40e022:	js     40e172 <mdf_get_ctl_info+0x192>
  40e028:	callq  404f30 <ini_info_get@plt>
  40e02d:	lea    0x1e0(%rax),%rsi
  40e034:	mov    $0x100,%edx
  40e039:	mov    %rbx,%rdi
  40e03c:	mov    %rax,%r12
  40e03f:	callq  404eb0 <strncpy@plt>
  40e044:	movb   $0x0,0x100(%rbx)
  40e04b:	mov    0x12914(%r12),%eax
  40e053:	mov    %eax,0x0(%r13)
  40e057:	xor    %eax,%eax
  40e059:	callq  405510 <ctl_sys_init@plt>
  40e05e:	xor    %esi,%esi
  40e060:	mov    %rbx,%rdi
  40e063:	callq  4053f0 <ctl_sys_add_file@plt>
  40e068:	xor    %eax,%eax
  40e06a:	callq  405020 <ctl_sys_enter@plt>
  40e06f:	xor    %edx,%edx
  40e071:	mov    %rbp,%rsi
  40e074:	mov    %rbx,%rdi
  40e077:	callq  404f00 <ctl_read_from_file@plt>
  40e07c:	test   %eax,%eax
  40e07e:	mov    %eax,%r13d
  40e081:	js     40e0e0 <mdf_get_ctl_info+0x100>
  40e083:	mov    0x0(%rbp),%rdx
  40e087:	mov    $0x292,%edi
  40e08c:	mov    0xd8(%rdx),%esi
  40e092:	callq  4054a0 <ini_set_value@plt>
  40e097:	mov    %r14,%rdi
  40e09a:	callq  40d250 <mdf_inst_is_active>
  40e09f:	mov    %eax,%r14d
  40e0a2:	xor    %eax,%eax
  40e0a4:	callq  404f80 <mpp_cfg_sys_mutex_free@plt>
  40e0a9:	xor    %eax,%eax
  40e0ab:	callq  404e70 <ini_enter@plt>
  40e0b0:	mov    %r12,%rdi
  40e0b3:	callq  404ed0 <ini_clear_trash@plt>
  40e0b8:	xor    %eax,%eax
  40e0ba:	callq  404d70 <ini_leave@plt>
  40e0bf:	callq  405360 <ini_mutex_free@plt>
  40e0c4:	xor    %eax,%eax
  40e0c6:	cmp    $0x1,%r14d
  40e0ca:	sete   %al
  40e0cd:	neg    %eax
  40e0cf:	pop    %rbx
  40e0d0:	pop    %rbp
  40e0d1:	pop    %r12
  40e0d3:	pop    %r13
  40e0d5:	pop    %r14
  40e0d7:	retq   
  40e0d8:	nopl   0x0(%rax,%rax,1)
  40e0e0:	cmp    $0xfffff771,%eax
  40e0e5:	mov    %rbx,%rdx
  40e0e8:	je     40e148 <mdf_get_ctl_info+0x168>
  40e0ea:	mov    0x21ceaf(%rip),%rcx        # 62afa0 <stderr@GLIBC_2.2.5>
  40e0f1:	lea    0x2938(%rip),%rsi        # 410a30 <__dso_handle+0xe68>
  40e0f8:	xor    %eax,%eax
  40e0fa:	mov    (%rcx),%rdi
  40e0fd:	callq  405000 <aq_fprintf_inner@plt>
  40e102:	mov    0x0(%rbp),%rdi
  40e106:	test   %rdi,%rdi
  40e109:	je     40e168 <mdf_get_ctl_info+0x188>
  40e10b:	callq  404ff0 <ctl_info_destory@plt>
  40e110:	xor    %eax,%eax
  40e112:	callq  404db0 <ctl_sys_destory@plt>
  40e117:	xor    %eax,%eax
  40e119:	callq  404f80 <mpp_cfg_sys_mutex_free@plt>
  40e11e:	xor    %eax,%eax
  40e120:	callq  404e70 <ini_enter@plt>
  40e125:	mov    %r12,%rdi
  40e128:	callq  404ed0 <ini_clear_trash@plt>
  40e12d:	xor    %eax,%eax
  40e12f:	callq  404d70 <ini_leave@plt>
  40e134:	callq  405360 <ini_mutex_free@plt>
  40e139:	pop    %rbx
  40e13a:	pop    %rbp
  40e13b:	pop    %r12
  40e13d:	mov    %r13d,%eax
  40e140:	pop    %r13
  40e142:	pop    %r14
  40e144:	retq   
  40e145:	nopl   (%rax)
  40e148:	mov    0x21ce51(%rip),%rdi        # 62afa0 <stderr@GLIBC_2.2.5>
  40e14f:	lea    0x1f7d(%rip),%rsi        # 4100d3 <__dso_handle+0x50b>
  40e156:	xor    %eax,%eax
  40e158:	mov    (%rdi),%rdi
  40e15b:	callq  405000 <aq_fprintf_inner@plt>
  40e160:	jmp    40e102 <mdf_get_ctl_info+0x122>
  40e162:	nopw   0x0(%rax,%rax,1)
  40e168:	xor    %eax,%eax
  40e16a:	callq  404f50 <ctl_sys_exit@plt>
  40e16f:	nop
  40e170:	jmp    40e110 <mdf_get_ctl_info+0x130>
  40e172:	callq  404f80 <mpp_cfg_sys_mutex_free@plt>
  40e177:	mov    0x21ce22(%rip),%r8        # 62afa0 <stderr@GLIBC_2.2.5>
  40e17e:	lea    0x22061b(%rip),%rdx        # 62e7a0 <fil_path>
  40e185:	lea    0x287c(%rip),%rsi        # 410a08 <__dso_handle+0xe40>
  40e18c:	mov    %r12d,%ecx
  40e18f:	xor    %eax,%eax
  40e191:	mov    (%r8),%rdi
  40e194:	callq  405000 <aq_fprintf_inner@plt>
  40e199:	mov    $0xffffff98,%eax
  40e19e:	jmpq   40e0cf <mdf_get_ctl_info+0xef>
  40e1a3:	nopl   (%rax)
  40e1a6:	nopw   %cs:0x0(%rax,%rax,1)

000000000040e1b0 <rlog_degrade_raft>:
  40e1b0:	push   %r13
  40e1b2:	push   %r12
  40e1b4:	mov    %rdi,%r12
  40e1b7:	push   %rbp
  40e1b8:	push   %rbx
  40e1b9:	sub    $0x18,%rsp
  40e1bd:	callq  405540 <.plt.got>
  40e1c2:	test   %eax,%eax
  40e1c4:	je     40e330 <rlog_degrade_raft+0x180>
  40e1ca:	mov    %r12,%rdi
  40e1cd:	callq  404ef0 <os_file_open_normal@plt>
  40e1d2:	lea    0x21d26b(%rip),%rbp        # 62b444 <file>
  40e1d9:	cmp    $0xffffffff,%eax
  40e1dc:	mov    %eax,0x0(%rbp)
  40e1df:	je     40e3b8 <rlog_degrade_raft+0x208>
  40e1e5:	lea    0x220794(%rip),%rax        # 62e980 <bufx>
  40e1ec:	lea    0x21e695(%rip),%rbx        # 62c888 <buf>
  40e1f3:	mov    $0x240,%ecx
  40e1f8:	xor    %esi,%esi
  40e1fa:	lea    0x1ff(%rax),%rdx
  40e201:	xor    %eax,%eax
  40e203:	and    $0xfffffffffffffe00,%rdx
  40e20a:	mov    %rdx,%rdi
  40e20d:	mov    %rdx,(%rbx)
  40e210:	rep stos %rax,%es:(%rdi)
  40e213:	mov    (%rbx),%rdx
  40e216:	mov    0x0(%rbp),%edi
  40e219:	mov    $0x1000,%cx
  40e21d:	callq  405350 <os_file_read_by_offset@plt>
  40e222:	test   %eax,%eax
  40e224:	je     40e350 <rlog_degrade_raft+0x1a0>
  40e22a:	mov    (%rbx),%rdi
  40e22d:	mov    %rsp,%rsi
  40e230:	callq  404df0 <rfil_hdr_get_ver@plt>
  40e235:	mov    %rsp,%rdi
  40e238:	callq  4050a0 <rfil_ver_to_number@plt>
  40e23d:	cmp    $0x7007,%eax
  40e242:	jne    40e300 <rlog_degrade_raft+0x150>
  40e248:	mov    (%rbx),%rdi
  40e24b:	callq  405480 <rfil_hdr_get_filid@plt>
  40e250:	mov    (%rbx),%rdi
  40e253:	mov    %eax,%r13d
  40e256:	callq  4051c0 <rfil_hdr_get_status@plt>
  40e25b:	cmp    $0x1,%eax
  40e25e:	jne    40e370 <rlog_degrade_raft+0x1c0>
  40e264:	mov    (%rbx),%rdi
  40e267:	lea    0x2203(%rip),%rsi        # 410471 <__dso_handle+0x8a9>
  40e26e:	callq  405010 <rfil_hdr_set_ver@plt>
  40e273:	mov    (%rbx),%rdi
  40e276:	xor    %esi,%esi
  40e278:	callq  405230 <rfil_hdr_set_l_term_id@plt>
  40e27d:	mov    (%rbx),%rdi
  40e280:	xor    %esi,%esi
  40e282:	callq  405440 <rfil_hdr_set_term_id@plt>
  40e287:	mov    (%rbx),%rdi
  40e28a:	xor    %esi,%esi
  40e28c:	callq  405100 <rfil_hdr_set_cmt_seqno@plt>
  40e291:	mov    (%rbx),%rdi
  40e294:	xor    %esi,%esi
  40e296:	callq  404f60 <rfil_hdr_set_cmt_lsn@plt>
  40e29b:	mov    (%rbx),%rdi
  40e29e:	xor    %esi,%esi
  40e2a0:	callq  405330 <rfil_hdr_set_hb_seqno@plt>
  40e2a5:	mov    (%rbx),%rdi
  40e2a8:	xor    %esi,%esi
  40e2aa:	callq  4053c0 <rfil_hdr_set_hb_lsn@plt>
  40e2af:	mov    (%rbx),%rdi
  40e2b2:	xor    %esi,%esi
  40e2b4:	callq  405450 <rfil_hdr_set_altnd_lsn@plt>
  40e2b9:	mov    (%rbx),%rdx
  40e2bc:	mov    0x0(%rbp),%edi
  40e2bf:	xor    %esi,%esi
  40e2c1:	mov    $0x1000,%ecx
  40e2c6:	callq  404ee0 <os_file_write_by_offset@plt>
  40e2cb:	test   %eax,%eax
  40e2cd:	je     40e398 <rlog_degrade_raft+0x1e8>
  40e2d3:	mov    0x0(%rbp),%edi
  40e2d6:	callq  405120 <os_file_close@plt>
  40e2db:	lea    0x1dc2(%rip),%rdi        # 4100a4 <__dso_handle+0x4dc>
  40e2e2:	mov    %r12,%rsi
  40e2e5:	xor    %eax,%eax
  40e2e7:	callq  405180 <aq_printf_inner@plt>
  40e2ec:	add    $0x18,%rsp
  40e2f0:	xor    %eax,%eax
  40e2f2:	pop    %rbx
  40e2f3:	pop    %rbp
  40e2f4:	pop    %r12
  40e2f6:	pop    %r13
  40e2f8:	retq   
  40e2f9:	nopl   0x0(%rax)
  40e300:	lea    0x1d64(%rip),%rdi        # 41006b <__dso_handle+0x4a3>
  40e307:	mov    %r12,%rsi
  40e30a:	xor    %eax,%eax
  40e30c:	callq  405180 <aq_printf_inner@plt>
  40e311:	xor    %eax,%eax
  40e313:	callq  406590 <db_mdf_exit>
  40e318:	add    $0x18,%rsp
  40e31c:	mov    $0xffffffff,%eax
  40e321:	pop    %rbx
  40e322:	pop    %rbp
  40e323:	pop    %r12
  40e325:	pop    %r13
  40e327:	retq   
  40e328:	nopl   0x0(%rax,%rax,1)
  40e330:	lea    0x1c46(%rip),%rdi        # 40ff7d <__dso_handle+0x3b5>
  40e337:	mov    %r12,%rsi
  40e33a:	callq  405180 <aq_printf_inner@plt>
  40e33f:	xor    %eax,%eax
  40e341:	callq  406590 <db_mdf_exit>
  40e346:	jmp    40e318 <rlog_degrade_raft+0x168>
  40e348:	nopl   0x0(%rax,%rax,1)
  40e350:	lea    0x1c52(%rip),%rdi        # 40ffa9 <__dso_handle+0x3e1>
  40e357:	mov    %r12,%rsi
  40e35a:	callq  405180 <aq_printf_inner@plt>
  40e35f:	xor    %eax,%eax
  40e361:	callq  406590 <db_mdf_exit>
  40e366:	jmp    40e318 <rlog_degrade_raft+0x168>
  40e368:	nopl   0x0(%rax,%rax,1)
  40e370:	test   %r13w,%r13w
  40e374:	jne    40e264 <rlog_degrade_raft+0xb4>
  40e37a:	lea    0x24e7(%rip),%rdi        # 410868 <__dso_handle+0xca0>
  40e381:	mov    %r12,%rsi
  40e384:	xor    %eax,%eax
  40e386:	callq  405180 <aq_printf_inner@plt>
  40e38b:	xor    %eax,%eax
  40e38d:	callq  406590 <db_mdf_exit>
  40e392:	jmp    40e318 <rlog_degrade_raft+0x168>
  40e394:	nopl   0x0(%rax)
  40e398:	lea    0x1cec(%rip),%rdi        # 41008b <__dso_handle+0x4c3>
  40e39f:	mov    %r12,%rsi
  40e3a2:	callq  405180 <aq_printf_inner@plt>
  40e3a7:	xor    %eax,%eax
  40e3a9:	callq  406590 <db_mdf_exit>
  40e3ae:	jmpq   40e318 <rlog_degrade_raft+0x168>
  40e3b3:	nopl   0x0(%rax,%rax,1)
  40e3b8:	lea    0x1bd5(%rip),%rdi        # 40ff94 <__dso_handle+0x3cc>
  40e3bf:	mov    %r12,%rsi
  40e3c2:	xor    %eax,%eax
  40e3c4:	callq  405180 <aq_printf_inner@plt>
  40e3c9:	xor    %eax,%eax
  40e3cb:	callq  406590 <db_mdf_exit>
  40e3d0:	jmpq   40e318 <rlog_degrade_raft+0x168>
  40e3d5:	nop
  40e3d6:	nopw   %cs:0x0(%rax,%rax,1)

000000000040e3e0 <mdf_degrade_rlog_raft>:
  40e3e0:	push   %r14
  40e3e2:	push   %r13
  40e3e4:	push   %r12
  40e3e6:	mov    %rdi,%r12
  40e3e9:	push   %rbp
  40e3ea:	push   %rbx
  40e3eb:	sub    $0x120,%rsp
  40e3f2:	lea    0x10(%rsp),%r13
  40e3f7:	lea    0x8(%rsp),%rsi
  40e3fc:	mov    %rsp,%rcx
  40e3ff:	movl   $0x0,0x4(%rsp)
  40e407:	mov    %r13,%rdx
  40e40a:	callq  40dfe0 <mdf_get_ctl_info>
  40e40f:	test   %eax,%eax
  40e411:	js     40e489 <mdf_degrade_rlog_raft+0xa9>
  40e413:	mov    0x8(%rsp),%rax
  40e418:	mov    0xc8(%rax),%rdx
  40e41f:	test   %rdx,%rdx
  40e422:	jne    40e43c <mdf_degrade_rlog_raft+0x5c>
  40e424:	jmp    40e4a0 <mdf_degrade_rlog_raft+0xc0>
  40e426:	nopw   %cs:0x0(%rax,%rax,1)
  40e430:	mov    0x288(%rdx),%rdx
  40e437:	test   %rdx,%rdx
  40e43a:	je     40e4a0 <mdf_degrade_rlog_raft+0xc0>
  40e43c:	cmpw   $0x2,(%rdx)
  40e440:	jne    40e430 <mdf_degrade_rlog_raft+0x50>
  40e442:	mov    0x258(%rdx),%rbx
  40e449:	test   %rbx,%rbx
  40e44c:	je     40e4a0 <mdf_degrade_rlog_raft+0xc0>
  40e44e:	lea    0x4(%rsp),%r14
  40e453:	jmp    40e464 <mdf_degrade_rlog_raft+0x84>
  40e455:	nopl   (%rax)
  40e458:	mov    0x248(%rbx),%rbx
  40e45f:	test   %rbx,%rbx
  40e462:	je     40e4a0 <mdf_degrade_rlog_raft+0xc0>
  40e464:	lea    0x4(%rbx),%rdi
  40e468:	mov    %r14,%rsi
  40e46b:	callq  40d7b0 <rlog_check_status>
  40e470:	test   %eax,%eax
  40e472:	mov    %eax,%ebp
  40e474:	jns    40e458 <mdf_degrade_rlog_raft+0x78>
  40e476:	mov    0x8(%rsp),%rdi
  40e47b:	callq  404ff0 <ctl_info_destory@plt>
  40e480:	xor    %eax,%eax
  40e482:	callq  404db0 <ctl_sys_destory@plt>
  40e487:	mov    %ebp,%eax
  40e489:	add    $0x120,%rsp
  40e490:	pop    %rbx
  40e491:	pop    %rbp
  40e492:	pop    %r12
  40e494:	pop    %r13
  40e496:	pop    %r14
  40e498:	retq   
  40e499:	nopl   0x0(%rax)
  40e4a0:	xor    %eax,%eax
  40e4a2:	mov    $0xffffffff,%ebp
  40e4a7:	callq  4087e0 <mdf_check_dsc_all_ep_is_ok>
  40e4ac:	test   %eax,%eax
  40e4ae:	je     40e476 <mdf_degrade_rlog_raft+0x96>
  40e4b0:	mov    0x8(%rsp),%rcx
  40e4b5:	mov    0xc8(%rcx),%r14
  40e4bc:	test   %r14,%r14
  40e4bf:	jne    40e4dc <mdf_degrade_rlog_raft+0xfc>
  40e4c1:	jmpq   40e568 <mdf_degrade_rlog_raft+0x188>
  40e4c6:	nopw   %cs:0x0(%rax,%rax,1)
  40e4d0:	mov    0x288(%r14),%r14
  40e4d7:	test   %r14,%r14
  40e4da:	je     40e518 <mdf_degrade_rlog_raft+0x138>
  40e4dc:	cmpw   $0x2,(%r14)
  40e4e1:	jne    40e4d0 <mdf_degrade_rlog_raft+0xf0>
  40e4e3:	mov    0x258(%r14),%rbx
  40e4ea:	test   %rbx,%rbx
  40e4ed:	jne    40e504 <mdf_degrade_rlog_raft+0x124>
  40e4ef:	jmp    40e4d0 <mdf_degrade_rlog_raft+0xf0>
  40e4f1:	nopl   0x0(%rax)
  40e4f8:	mov    0x248(%rbx),%rbx
  40e4ff:	test   %rbx,%rbx
  40e502:	je     40e4d0 <mdf_degrade_rlog_raft+0xf0>
  40e504:	lea    0x4(%rbx),%rdi
  40e508:	callq  40e1b0 <rlog_degrade_raft>
  40e50d:	test   %eax,%eax
  40e50f:	mov    %eax,%ebp
  40e511:	jns    40e4f8 <mdf_degrade_rlog_raft+0x118>
  40e513:	jmpq   40e476 <mdf_degrade_rlog_raft+0x96>
  40e518:	mov    0x8(%rsp),%rsi
  40e51d:	mov    %r12,%rdi
  40e520:	callq  4053a0 <ctl_info_flush@plt>
  40e525:	test   %eax,%eax
  40e527:	mov    %eax,%ebp
  40e529:	js     40e548 <mdf_degrade_rlog_raft+0x168>
  40e52b:	mov    0x21c90e(%rip),%rdi        # 62ae40 <stdout@GLIBC_2.2.5>
  40e532:	lea    0x2ef7(%rip),%rsi        # 411430 <__dso_handle+0x1868>
  40e539:	xor    %eax,%eax
  40e53b:	mov    (%rdi),%rdi
  40e53e:	callq  405000 <aq_fprintf_inner@plt>
  40e543:	jmpq   40e476 <mdf_degrade_rlog_raft+0x96>
  40e548:	mov    0x21ca51(%rip),%r8        # 62afa0 <stderr@GLIBC_2.2.5>
  40e54f:	lea    0x1b9b(%rip),%rsi        # 4100f1 <__dso_handle+0x529>
  40e556:	mov    %r13,%rdx
  40e559:	xor    %eax,%eax
  40e55b:	mov    (%r8),%rdi
  40e55e:	callq  405000 <aq_fprintf_inner@plt>
  40e563:	jmpq   40e476 <mdf_degrade_rlog_raft+0x96>
  40e568:	mov    %rcx,%rsi
  40e56b:	jmp    40e51d <mdf_degrade_rlog_raft+0x13d>
  40e56d:	nopl   (%rax)

000000000040e570 <mdf_degrade_rlog>:
  40e570:	cmp    $0x1,%esi
  40e573:	je     40e5b0 <mdf_degrade_rlog+0x40>
  40e575:	cmp    $0x2,%esi
  40e578:	jne    40e580 <mdf_degrade_rlog+0x10>
  40e57a:	jmpq   40e3e0 <mdf_degrade_rlog_raft>
  40e57f:	nop
  40e580:	sub    $0x8,%rsp
  40e584:	mov    0x21ca15(%rip),%rax        # 62afa0 <stderr@GLIBC_2.2.5>
  40e58b:	lea    0x2ece(%rip),%rsi        # 411460 <__dso_handle+0x1898>
  40e592:	mov    (%rax),%rdi
  40e595:	xor    %eax,%eax
  40e597:	callq  405000 <aq_fprintf_inner@plt>
  40e59c:	mov    $0xfffffcde,%eax
  40e5a1:	add    $0x8,%rsp
  40e5a5:	retq   
  40e5a6:	nopw   %cs:0x0(%rax,%rax,1)
  40e5b0:	jmpq   4088e0 <mdf_degrade_rlog_pkg>
  40e5b5:	nop
  40e5b6:	nopw   %cs:0x0(%rax,%rax,1)

000000000040e5c0 <mdf_upgrade_system_page_for_pseg_stat>:
  40e5c0:	push   %r15
  40e5c2:	xor    %edx,%edx
  40e5c4:	push   %r14
  40e5c6:	mov    %rdi,%r14
  40e5c9:	push   %r13
  40e5cb:	push   %r12
  40e5cd:	push   %rbp
  40e5ce:	push   %rbx
  40e5cf:	sub    $0x238,%rsp
  40e5d6:	mov    %esi,0x4(%rsp)
  40e5da:	xor    %esi,%esi
  40e5dc:	callq  4050e0 <ctl_find_file_by_id@plt>
  40e5e1:	test   %rax,%rax
  40e5e4:	mov    %rax,%rbx
  40e5e7:	je     40ea16 <mdf_upgrade_system_page_for_pseg_stat+0x456>
  40e5ed:	lea    0x10(%rsp),%r12
  40e5f2:	lea    0x4(%rax),%rsi
  40e5f6:	mov    %r12,%rdi
  40e5f9:	callq  405040 <strcpy@plt>
  40e5fe:	lea    0x120(%rsp),%rax
  40e606:	lea    0x105(%rbx),%rsi
  40e60d:	mov    %rax,%rdi
  40e610:	mov    %rax,0x8(%rsp)
  40e615:	callq  405040 <strcpy@plt>
  40e61a:	mov    %r12,%rdi
  40e61d:	callq  405540 <.plt.got>
  40e622:	test   %eax,%eax
  40e624:	je     40e8a0 <mdf_upgrade_system_page_for_pseg_stat+0x2e0>
  40e62a:	mov    %r12,%rdi
  40e62d:	callq  404ef0 <os_file_open_normal@plt>
  40e632:	cmp    $0xffffffff,%eax
  40e635:	mov    %eax,%ebx
  40e637:	je     40e97e <mdf_upgrade_system_page_for_pseg_stat+0x3be>
  40e63d:	lea    0x22033c(%rip),%rdx        # 62e980 <bufx>
  40e644:	lea    0x21e23d(%rip),%r15        # 62c888 <buf>
  40e64b:	xor    %esi,%esi
  40e64d:	mov    $0x100000,%ecx
  40e652:	mov    %eax,%edi
  40e654:	lea    0x1ff(%rdx),%rdx
  40e65b:	and    $0xfffffffffffffe00,%rdx
  40e662:	mov    %rdx,(%r15)
  40e665:	callq  405350 <os_file_read_by_offset@plt>
  40e66a:	test   %eax,%eax
  40e66c:	je     40e920 <mdf_upgrade_system_page_for_pseg_stat+0x360>
  40e672:	mov    (%r15),%rdx
  40e675:	mov    0x84(%rdx),%ebp
  40e67b:	test   $0xfff,%ebp
  40e681:	jne    40e8e0 <mdf_upgrade_system_page_for_pseg_stat+0x320>
  40e687:	lea    0x0(,%rbp,4),%r13d
  40e68f:	mov    %ebp,%ecx
  40e691:	mov    %ebx,%edi
  40e693:	mov    %r13,%rsi
  40e696:	callq  405350 <os_file_read_by_offset@plt>
  40e69b:	test   %eax,%eax
  40e69d:	je     40e920 <mdf_upgrade_system_page_for_pseg_stat+0x360>
  40e6a3:	mov    (%r15),%r15
  40e6a6:	lea    0x220293(%rip),%rsi        # 62e940 <group_id>
  40e6ad:	lea    0x2200ac(%rip),%r8        # 62e760 <file_id>
  40e6b4:	lea    0x3204e5(%rip),%r10        # 72eba0 <page_no>
  40e6bb:	movzwl (%r15),%ecx
  40e6bf:	movzwl 0x2(%r15),%edi
  40e6c4:	cmpb   $0x1,0x3d5(%r15)
  40e6cc:	mov    0x4(%r15),%r9d
  40e6d0:	mov    %cx,(%rsi)
  40e6d3:	mov    %edi,(%r8)
  40e6d6:	mov    %r9d,(%r10)
  40e6d9:	je     40e9d8 <mdf_upgrade_system_page_for_pseg_stat+0x418>
  40e6df:	mov    0x4(%rsp),%edx
  40e6e3:	mov    %ebp,%esi
  40e6e5:	mov    %r14,%rdi
  40e6e8:	callq  40da50 <mdf_check_svr_shtd_normal>
  40e6ed:	test   %eax,%eax
  40e6ef:	js     40e9f7 <mdf_upgrade_system_page_for_pseg_stat+0x437>
  40e6f5:	mov    0x949(%r15),%r14d
  40e6fc:	lea    0x1d73(%rip),%rdi        # 410476 <__dso_handle+0x8ae>
  40e703:	callq  4050b0 <utl_version_to_number@plt>
  40e708:	cmp    %r14d,%eax
  40e70b:	jae    40e9b9 <mdf_upgrade_system_page_for_pseg_stat+0x3f9>
  40e711:	movzbl 0x94d(%r15),%r11d
  40e719:	lea    -0x1(%r11),%eax
  40e71d:	cmp    $0x1,%al
  40e71f:	ja     40e810 <mdf_upgrade_system_page_for_pseg_stat+0x250>
  40e725:	cmpb   $0x0,0x204(%r15)
  40e72d:	movl   $0x0,0x949(%r15)
  40e738:	movb   $0x0,0x94d(%r15)
  40e740:	mov    %r11b,0x949(%r15)
  40e747:	jne    40e7f0 <mdf_upgrade_system_page_for_pseg_stat+0x230>
  40e74d:	mov    %ebp,%ecx
  40e74f:	mov    %r15,%rdx
  40e752:	mov    %r13,%rsi
  40e755:	mov    %ebx,%edi
  40e757:	callq  404ee0 <os_file_write_by_offset@plt>
  40e75c:	test   %eax,%eax
  40e75e:	je     40e960 <mdf_upgrade_system_page_for_pseg_stat+0x3a0>
  40e764:	mov    %ebx,%edi
  40e766:	callq  405130 <os_file_flush@plt>
  40e76b:	mov    %ebx,%edi
  40e76d:	callq  405120 <os_file_close@plt>
  40e772:	mov    0x8(%rsp),%rdi
  40e777:	callq  404ef0 <os_file_open_normal@plt>
  40e77c:	cmp    $0xffffffff,%eax
  40e77f:	mov    %eax,%ebx
  40e781:	je     40e7a8 <mdf_upgrade_system_page_for_pseg_stat+0x1e8>
  40e783:	mov    %ebp,%ecx
  40e785:	mov    %r15,%rdx
  40e788:	mov    %r13,%rsi
  40e78b:	mov    %eax,%edi
  40e78d:	callq  404ee0 <os_file_write_by_offset@plt>
  40e792:	test   %eax,%eax
  40e794:	je     40e850 <mdf_upgrade_system_page_for_pseg_stat+0x290>
  40e79a:	mov    %ebx,%edi
  40e79c:	callq  405130 <os_file_flush@plt>
  40e7a1:	mov    %ebx,%edi
  40e7a3:	callq  405120 <os_file_close@plt>
  40e7a8:	lea    0x1cd2(%rip),%rsi        # 410481 <__dso_handle+0x8b9>
  40e7af:	mov    %r12,%rdx
  40e7b2:	mov    $0x2,%edi
  40e7b7:	xor    %eax,%eax
  40e7b9:	callq  405210 <elog_report_ex@plt>
  40e7be:	mov    %r12,%rdx
  40e7c1:	mov    0x21c678(%rip),%r12        # 62ae40 <stdout@GLIBC_2.2.5>
  40e7c8:	lea    0x1cb2(%rip),%rsi        # 410481 <__dso_handle+0x8b9>
  40e7cf:	xor    %eax,%eax
  40e7d1:	mov    (%r12),%rdi
  40e7d5:	callq  405000 <aq_fprintf_inner@plt>
  40e7da:	xor    %eax,%eax
  40e7dc:	add    $0x238,%rsp
  40e7e3:	pop    %rbx
  40e7e4:	pop    %rbp
  40e7e5:	pop    %r12
  40e7e7:	pop    %r13
  40e7e9:	pop    %r14
  40e7eb:	pop    %r15
  40e7ed:	retq   
  40e7ee:	xchg   %ax,%ax
  40e7f0:	mov    %ebp,%edx
  40e7f2:	mov    $0x1,%esi
  40e7f7:	mov    %r15,%rdi
  40e7fa:	callq  404de0 <os_file_gen_page_checksum@plt>
  40e7ff:	mov    %eax,0x18(%r15)
  40e803:	jmpq   40e74d <mdf_upgrade_system_page_for_pseg_stat+0x18d>
  40e808:	nopl   0x0(%rax,%rax,1)
  40e810:	lea    0x2d39(%rip),%rsi        # 411550 <__dso_handle+0x1988>
  40e817:	mov    $0x4,%edi
  40e81c:	xor    %eax,%eax
  40e81e:	callq  405210 <elog_report_ex@plt>
  40e823:	lea    0x2d26(%rip),%rsi        # 411550 <__dso_handle+0x1988>
  40e82a:	mov    0x21c60f(%rip),%rdx        # 62ae40 <stdout@GLIBC_2.2.5>
  40e831:	xor    %eax,%eax
  40e833:	mov    (%rdx),%rdi
  40e836:	callq  405000 <aq_fprintf_inner@plt>
  40e83b:	mov    %ebx,%edi
  40e83d:	callq  405120 <os_file_close@plt>
  40e842:	mov    $0xffffffff,%eax
  40e847:	jmp    40e7dc <mdf_upgrade_system_page_for_pseg_stat+0x21c>
  40e849:	nopl   0x0(%rax)
  40e850:	mov    0x8(%rsp),%rbp
  40e855:	lea    0x1bfe(%rip),%rsi        # 41045a <__dso_handle+0x892>
  40e85c:	mov    $0x4,%edi
  40e861:	xor    %eax,%eax
  40e863:	mov    %rbp,%rdx
  40e866:	callq  405210 <elog_report_ex@plt>
  40e86b:	mov    %rbp,%rdx
  40e86e:	mov    0x21c5cb(%rip),%r13        # 62ae40 <stdout@GLIBC_2.2.5>
  40e875:	lea    0x1bde(%rip),%rsi        # 41045a <__dso_handle+0x892>
  40e87c:	xor    %eax,%eax
  40e87e:	mov    0x0(%r13),%rdi
  40e882:	callq  405000 <aq_fprintf_inner@plt>
  40e887:	mov    %ebx,%edi
  40e889:	callq  405120 <os_file_close@plt>
  40e88e:	mov    $0xffffee3c,%eax
  40e893:	jmpq   40e7dc <mdf_upgrade_system_page_for_pseg_stat+0x21c>
  40e898:	nopl   0x0(%rax,%rax,1)
  40e8a0:	lea    0x16d6(%rip),%rsi        # 40ff7d <__dso_handle+0x3b5>
  40e8a7:	mov    %r12,%rdx
  40e8aa:	mov    $0x4,%edi
  40e8af:	callq  405210 <elog_report_ex@plt>
  40e8b4:	mov    0x21c6e5(%rip),%rdi        # 62afa0 <stderr@GLIBC_2.2.5>
  40e8bb:	lea    0x16bb(%rip),%rsi        # 40ff7d <__dso_handle+0x3b5>
  40e8c2:	mov    %r12,%rdx
  40e8c5:	xor    %eax,%eax
  40e8c7:	mov    (%rdi),%rdi
  40e8ca:	callq  405000 <aq_fprintf_inner@plt>
  40e8cf:	mov    $0xffffff84,%eax
  40e8d4:	jmpq   40e7dc <mdf_upgrade_system_page_for_pseg_stat+0x21c>
  40e8d9:	nopl   0x0(%rax)
  40e8e0:	lea    0x2a49(%rip),%rsi        # 411330 <__dso_handle+0x1768>
  40e8e7:	mov    %r12,%rcx
  40e8ea:	mov    %ebp,%edx
  40e8ec:	mov    $0x4,%edi
  40e8f1:	xor    %eax,%eax
  40e8f3:	callq  405210 <elog_report_ex@plt>
  40e8f8:	lea    0x2a31(%rip),%rdi        # 411330 <__dso_handle+0x1768>
  40e8ff:	mov    %r12,%rdx
  40e902:	mov    %ebp,%esi
  40e904:	xor    %eax,%eax
  40e906:	callq  405180 <aq_printf_inner@plt>
  40e90b:	mov    %ebx,%edi
  40e90d:	callq  405120 <os_file_close@plt>
  40e912:	mov    $0xffffffff,%eax
  40e917:	jmpq   40e7dc <mdf_upgrade_system_page_for_pseg_stat+0x21c>
  40e91c:	nopl   0x0(%rax)
  40e920:	lea    0x1aed(%rip),%rsi        # 410414 <__dso_handle+0x84c>
  40e927:	mov    %r12,%rdx
  40e92a:	mov    $0x4,%edi
  40e92f:	callq  405210 <elog_report_ex@plt>
  40e934:	mov    0x21c665(%rip),%r15        # 62afa0 <stderr@GLIBC_2.2.5>
  40e93b:	lea    0x1ad2(%rip),%rsi        # 410414 <__dso_handle+0x84c>
  40e942:	mov    %r12,%rdx
  40e945:	xor    %eax,%eax
  40e947:	mov    (%r15),%rdi
  40e94a:	callq  405000 <aq_fprintf_inner@plt>
  40e94f:	mov    %ebx,%edi
  40e951:	callq  405120 <os_file_close@plt>
  40e956:	mov    $0xffffffff,%eax
  40e95b:	jmpq   40e7dc <mdf_upgrade_system_page_for_pseg_stat+0x21c>
  40e960:	lea    0x1af3(%rip),%rsi        # 41045a <__dso_handle+0x892>
  40e967:	mov    %r12,%rdx
  40e96a:	mov    $0x4,%edi
  40e96f:	xor    %eax,%eax
  40e971:	callq  405210 <elog_report_ex@plt>
  40e976:	mov    %r12,%rdx
  40e979:	jmpq   40e86e <mdf_upgrade_system_page_for_pseg_stat+0x2ae>
  40e97e:	lea    0x1aa5(%rip),%rsi        # 41042a <__dso_handle+0x862>
  40e985:	mov    %r12,%rdx
  40e988:	mov    $0x4,%edi
  40e98d:	xor    %eax,%eax
  40e98f:	callq  405210 <elog_report_ex@plt>
  40e994:	mov    0x21c605(%rip),%rcx        # 62afa0 <stderr@GLIBC_2.2.5>
  40e99b:	lea    0x1a88(%rip),%rsi        # 41042a <__dso_handle+0x862>
  40e9a2:	mov    %r12,%rdx
  40e9a5:	xor    %eax,%eax
  40e9a7:	mov    (%rcx),%rdi
  40e9aa:	callq  405000 <aq_fprintf_inner@plt>
  40e9af:	mov    $0xffffee3e,%eax
  40e9b4:	jmpq   40e7dc <mdf_upgrade_system_page_for_pseg_stat+0x21c>
  40e9b9:	lea    0x2b50(%rip),%rsi        # 411510 <__dso_handle+0x1948>
  40e9c0:	mov    $0x4,%edi
  40e9c5:	xor    %eax,%eax
  40e9c7:	callq  405210 <elog_report_ex@plt>
  40e9cc:	lea    0x2b3d(%rip),%rsi        # 411510 <__dso_handle+0x1948>
  40e9d3:	jmpq   40e82a <mdf_upgrade_system_page_for_pseg_stat+0x26a>
  40e9d8:	lea    0x2ab1(%rip),%rsi        # 411490 <__dso_handle+0x18c8>
  40e9df:	mov    $0x4,%edi
  40e9e4:	xor    %eax,%eax
  40e9e6:	callq  405210 <elog_report_ex@plt>
  40e9eb:	lea    0x2a9e(%rip),%rsi        # 411490 <__dso_handle+0x18c8>
  40e9f2:	jmpq   40e82a <mdf_upgrade_system_page_for_pseg_stat+0x26a>
  40e9f7:	lea    0x2aea(%rip),%rsi        # 4114e8 <__dso_handle+0x1920>
  40e9fe:	mov    $0x4,%edi
  40ea03:	xor    %eax,%eax
  40ea05:	callq  405210 <elog_report_ex@plt>
  40ea0a:	lea    0x2ad7(%rip),%rsi        # 4114e8 <__dso_handle+0x1920>
  40ea11:	jmpq   40e82a <mdf_upgrade_system_page_for_pseg_stat+0x26a>
  40ea16:	lea    0x28e3(%rip),%rsi        # 411300 <__dso_handle+0x1738>
  40ea1d:	mov    $0x4,%edi
  40ea22:	xor    %eax,%eax
  40ea24:	callq  405210 <elog_report_ex@plt>
  40ea29:	mov    0x21c570(%rip),%r8        # 62afa0 <stderr@GLIBC_2.2.5>
  40ea30:	lea    0x28c9(%rip),%rsi        # 411300 <__dso_handle+0x1738>
  40ea37:	xor    %eax,%eax
  40ea39:	mov    (%r8),%rdi
  40ea3c:	callq  405000 <aq_fprintf_inner@plt>
  40ea41:	mov    $0xffffff84,%eax
  40ea46:	jmpq   40e7dc <mdf_upgrade_system_page_for_pseg_stat+0x21c>
  40ea4b:	nopl   0x0(%rax,%rax,1)

000000000040ea50 <mdf_upgrade_pseg_mgr_stat>:
  40ea50:	push   %rbx
  40ea51:	sub    $0x160,%rsp
  40ea58:	lea    0x4(%rsp),%rcx
  40ea5d:	lea    0x50(%rsp),%rdx
  40ea62:	lea    0x8(%rsp),%rsi
  40ea67:	callq  40dfe0 <mdf_get_ctl_info>
  40ea6c:	test   %eax,%eax
  40ea6e:	js     40eacb <mdf_upgrade_pseg_mgr_stat+0x7b>
  40ea70:	mov    0x8(%rsp),%rax
  40ea75:	lea    0x1a1f(%rip),%rdi        # 41049b <__dso_handle+0x8d3>
  40ea7c:	mov    0x8c(%rax),%ebx
  40ea82:	callq  4050b0 <utl_version_to_number@plt>
  40ea87:	cmp    %eax,%ebx
  40ea89:	jb     40ead8 <mdf_upgrade_pseg_mgr_stat+0x88>
  40ea8b:	mov    0x8(%rsp),%rdx
  40ea90:	lea    0x1a0f(%rip),%rdi        # 4104a6 <__dso_handle+0x8de>
  40ea97:	mov    0x8c(%rdx),%ebx
  40ea9d:	callq  4050b0 <utl_version_to_number@plt>
  40eaa2:	cmp    %eax,%ebx
  40eaa4:	ja     40ead8 <mdf_upgrade_pseg_mgr_stat+0x88>
  40eaa6:	mov    0x8(%rsp),%rdi
  40eaab:	mov    0x4(%rsp),%esi
  40eaaf:	callq  40e5c0 <mdf_upgrade_system_page_for_pseg_stat>
  40eab4:	test   %eax,%eax
  40eab6:	mov    0x8(%rsp),%rdi
  40eabb:	js     40eb23 <mdf_upgrade_pseg_mgr_stat+0xd3>
  40eabd:	callq  404ff0 <ctl_info_destory@plt>
  40eac2:	xor    %eax,%eax
  40eac4:	callq  404db0 <ctl_sys_destory@plt>
  40eac9:	xor    %eax,%eax
  40eacb:	add    $0x160,%rsp
  40ead2:	pop    %rbx
  40ead3:	retq   
  40ead4:	nopl   0x0(%rax)
  40ead8:	mov    0x8(%rsp),%rcx
  40eadd:	lea    0x10(%rsp),%rbx
  40eae2:	mov    %rbx,%rsi
  40eae5:	mov    0x8c(%rcx),%edi
  40eaeb:	callq  4052e0 <utl_number_to_version@plt>
  40eaf0:	mov    0x21c4a9(%rip),%rdi        # 62afa0 <stderr@GLIBC_2.2.5>
  40eaf7:	lea    0x2a92(%rip),%rsi        # 411590 <__dso_handle+0x19c8>
  40eafe:	mov    %rbx,%rdx
  40eb01:	xor    %eax,%eax
  40eb03:	mov    (%rdi),%rdi
  40eb06:	callq  405000 <aq_fprintf_inner@plt>
  40eb0b:	mov    0x8(%rsp),%rdi
  40eb10:	callq  404ff0 <ctl_info_destory@plt>
  40eb15:	xor    %eax,%eax
  40eb17:	callq  404db0 <ctl_sys_destory@plt>
  40eb1c:	mov    $0xffffffff,%eax
  40eb21:	jmp    40eacb <mdf_upgrade_pseg_mgr_stat+0x7b>
  40eb23:	callq  404ff0 <ctl_info_destory@plt>
  40eb28:	xor    %eax,%eax
  40eb2a:	callq  404db0 <ctl_sys_destory@plt>
  40eb2f:	mov    $0xffffffff,%eax
  40eb34:	jmp    40eacb <mdf_upgrade_pseg_mgr_stat+0x7b>
  40eb36:	nopw   %cs:0x0(%rax,%rax,1)

000000000040eb40 <mdf_degrade_pseg_with_mgr>:
  40eb40:	push   %r12
  40eb42:	push   %rbp
  40eb43:	mov    %rdi,%rbp
  40eb46:	push   %rbx
  40eb47:	sub    $0x120,%rsp
  40eb4e:	lea    0x10(%rsp),%rbx
  40eb53:	lea    0x4(%rsp),%rcx
  40eb58:	lea    0x8(%rsp),%rsi
  40eb5d:	mov    %rbx,%rdx
  40eb60:	callq  40dfe0 <mdf_get_ctl_info>
  40eb65:	test   %eax,%eax
  40eb67:	js     40ec00 <mdf_degrade_pseg_with_mgr+0xc0>
  40eb6d:	mov    0x8(%rsp),%rdi
  40eb72:	mov    0x98(%rdi),%edx
  40eb78:	cmp    $0x7000b,%edx
  40eb7e:	jne    40ec50 <mdf_degrade_pseg_with_mgr+0x110>
  40eb84:	mov    0x4(%rsp),%esi
  40eb88:	callq  40db80 <mdf_degrade_system_page>
  40eb8d:	test   %eax,%eax
  40eb8f:	js     40ec68 <mdf_degrade_pseg_with_mgr+0x128>
  40eb95:	lea    0x1916(%rip),%rdi        # 4104b2 <__dso_handle+0x8ea>
  40eb9c:	mov    0x8(%rsp),%r12
  40eba1:	callq  4050b0 <utl_version_to_number@plt>
  40eba6:	mov    0x8(%rsp),%rsi
  40ebab:	mov    %eax,0x8c(%r12)
  40ebb3:	mov    %rbp,%rdi
  40ebb6:	movl   $0x7000a,0x98(%rsi)
  40ebc0:	callq  4053a0 <ctl_info_flush@plt>
  40ebc5:	test   %eax,%eax
  40ebc7:	mov    %eax,%ebp
  40ebc9:	js     40ec10 <mdf_degrade_pseg_with_mgr+0xd0>
  40ebcb:	lea    0x2a36(%rip),%rdi        # 411608 <__dso_handle+0x1a40>
  40ebd2:	mov    %rbx,%rsi
  40ebd5:	xor    %eax,%eax
  40ebd7:	callq  405180 <aq_printf_inner@plt>
  40ebdc:	lea    0x2a55(%rip),%rdi        # 411638 <__dso_handle+0x1a70>
  40ebe3:	mov    %rbx,%rsi
  40ebe6:	xor    %eax,%eax
  40ebe8:	callq  405180 <aq_printf_inner@plt>
  40ebed:	mov    0x8(%rsp),%rdi
  40ebf2:	callq  404ff0 <ctl_info_destory@plt>
  40ebf7:	xor    %eax,%eax
  40ebf9:	callq  404db0 <ctl_sys_destory@plt>
  40ebfe:	xor    %eax,%eax
  40ec00:	add    $0x120,%rsp
  40ec07:	pop    %rbx
  40ec08:	pop    %rbp
  40ec09:	pop    %r12
  40ec0b:	retq   
  40ec0c:	nopl   0x0(%rax)
  40ec10:	mov    0x21c389(%rip),%rax        # 62afa0 <stderr@GLIBC_2.2.5>
  40ec17:	lea    0x14d3(%rip),%rsi        # 4100f1 <__dso_handle+0x529>
  40ec1e:	mov    %rbx,%rdx
  40ec21:	mov    (%rax),%rdi
  40ec24:	xor    %eax,%eax
  40ec26:	callq  405000 <aq_fprintf_inner@plt>
  40ec2b:	mov    0x8(%rsp),%rdi
  40ec30:	callq  404ff0 <ctl_info_destory@plt>
  40ec35:	xor    %eax,%eax
  40ec37:	callq  404db0 <ctl_sys_destory@plt>
  40ec3c:	add    $0x120,%rsp
  40ec43:	mov    %ebp,%eax
  40ec45:	pop    %rbx
  40ec46:	pop    %rbp
  40ec47:	pop    %r12
  40ec49:	retq   
  40ec4a:	nopw   0x0(%rax,%rax,1)
  40ec50:	mov    0x21c349(%rip),%rcx        # 62afa0 <stderr@GLIBC_2.2.5>
  40ec57:	lea    0x296a(%rip),%rsi        # 4115c8 <__dso_handle+0x1a00>
  40ec5e:	xor    %eax,%eax
  40ec60:	mov    (%rcx),%rdi
  40ec63:	callq  405000 <aq_fprintf_inner@plt>
  40ec68:	mov    0x8(%rsp),%rdi
  40ec6d:	callq  404ff0 <ctl_info_destory@plt>
  40ec72:	xor    %eax,%eax
  40ec74:	callq  404db0 <ctl_sys_destory@plt>
  40ec79:	mov    $0xffffffff,%eax
  40ec7e:	jmpq   40ec00 <mdf_degrade_pseg_with_mgr+0xc0>
  40ec83:	nopl   (%rax)
  40ec86:	nopw   %cs:0x0(%rax,%rax,1)

000000000040ec90 <mdf_degrade_database_with_fresh_ep>:
  40ec90:	push   %r14
  40ec92:	push   %r13
  40ec94:	mov    %rdi,%r13
  40ec97:	push   %r12
  40ec99:	push   %rbp
  40ec9a:	push   %rbx
  40ec9b:	sub    $0x120,%rsp
  40eca2:	lea    0x10(%rsp),%r12
  40eca7:	lea    0x8(%rsp),%rsi
  40ecac:	mov    %rsp,%rcx
  40ecaf:	movl   $0x0,0x4(%rsp)
  40ecb7:	mov    %r12,%rdx
  40ecba:	callq  40dfe0 <mdf_get_ctl_info>
  40ecbf:	test   %eax,%eax
  40ecc1:	js     40ed04 <mdf_degrade_database_with_fresh_ep+0x74>
  40ecc3:	mov    0x8(%rsp),%rcx
  40ecc8:	mov    0x98(%rcx),%edx
  40ecce:	cmp    $0x7000c,%edx
  40ecd4:	je     40ed18 <mdf_degrade_database_with_fresh_ep+0x88>
  40ecd6:	mov    0x21c2c3(%rip),%r8        # 62afa0 <stderr@GLIBC_2.2.5>
  40ecdd:	lea    0x28e4(%rip),%rsi        # 4115c8 <__dso_handle+0x1a00>
  40ece4:	xor    %eax,%eax
  40ece6:	mov    (%r8),%rdi
  40ece9:	callq  405000 <aq_fprintf_inner@plt>
  40ecee:	mov    0x8(%rsp),%rdi
  40ecf3:	callq  404ff0 <ctl_info_destory@plt>
  40ecf8:	xor    %eax,%eax
  40ecfa:	callq  404db0 <ctl_sys_destory@plt>
  40ecff:	mov    $0xffffffff,%eax
  40ed04:	add    $0x120,%rsp
  40ed0b:	pop    %rbx
  40ed0c:	pop    %rbp
  40ed0d:	pop    %r12
  40ed0f:	pop    %r13
  40ed11:	pop    %r14
  40ed13:	retq   
  40ed14:	nopl   0x0(%rax)
  40ed18:	cmpl   $0x1,0xd8(%rcx)
  40ed1f:	lea    0x294a(%rip),%rsi        # 411670 <__dso_handle+0x1aa8>
  40ed26:	jbe    40ed68 <mdf_degrade_database_with_fresh_ep+0xd8>
  40ed28:	mov    0x21c271(%rip),%rdx        # 62afa0 <stderr@GLIBC_2.2.5>
  40ed2f:	xor    %eax,%eax
  40ed31:	mov    $0xffffffff,%ebp
  40ed36:	mov    (%rdx),%rdi
  40ed39:	callq  405000 <aq_fprintf_inner@plt>
  40ed3e:	mov    0x8(%rsp),%rdi
  40ed43:	callq  404ff0 <ctl_info_destory@plt>
  40ed48:	xor    %eax,%eax
  40ed4a:	callq  404db0 <ctl_sys_destory@plt>
  40ed4f:	add    $0x120,%rsp
  40ed56:	mov    %ebp,%eax
  40ed58:	pop    %rbx
  40ed59:	pop    %rbp
  40ed5a:	pop    %r12
  40ed5c:	pop    %r13
  40ed5e:	pop    %r14
  40ed60:	retq   
  40ed61:	nopl   0x0(%rax)
  40ed68:	cmpl   $0x1,(%rsp)
  40ed6c:	lea    0x2925(%rip),%rsi        # 411698 <__dso_handle+0x1ad0>
  40ed73:	je     40ed28 <mdf_degrade_database_with_fresh_ep+0x98>
  40ed75:	mov    0xc8(%rcx),%rax
  40ed7c:	test   %rax,%rax
  40ed7f:	jne    40ed94 <mdf_degrade_database_with_fresh_ep+0x104>
  40ed81:	jmp    40edf0 <mdf_degrade_database_with_fresh_ep+0x160>
  40ed83:	nopl   0x0(%rax,%rax,1)
  40ed88:	mov    0x288(%rax),%rax
  40ed8f:	test   %rax,%rax
  40ed92:	je     40edf0 <mdf_degrade_database_with_fresh_ep+0x160>
  40ed94:	cmpw   $0x2,(%rax)
  40ed98:	jne    40ed88 <mdf_degrade_database_with_fresh_ep+0xf8>
  40ed9a:	mov    0x258(%rax),%rbx
  40eda1:	test   %rbx,%rbx
  40eda4:	je     40edf0 <mdf_degrade_database_with_fresh_ep+0x160>
  40eda6:	lea    0x4(%rsp),%r14
  40edab:	jmp    40edc0 <mdf_degrade_database_with_fresh_ep+0x130>
  40edad:	nopl   (%rax)
  40edb0:	mov    0x248(%rbx),%rbx
  40edb7:	test   %rbx,%rbx
  40edba:	je     40ee60 <mdf_degrade_database_with_fresh_ep+0x1d0>
  40edc0:	lea    0x4(%rbx),%rdi
  40edc4:	mov    %r14,%rsi
  40edc7:	callq  40d7b0 <rlog_check_status>
  40edcc:	test   %eax,%eax
  40edce:	mov    %eax,%ebp
  40edd0:	js     40ed3e <mdf_degrade_database_with_fresh_ep+0xae>
  40edd6:	cmpl   $0x1,0x4(%rsp)
  40eddb:	jne    40edb0 <mdf_degrade_database_with_fresh_ep+0x120>
  40eddd:	lea    0x28dc(%rip),%rsi        # 4116c0 <__dso_handle+0x1af8>
  40ede4:	jmpq   40ed28 <mdf_degrade_database_with_fresh_ep+0x98>
  40ede9:	nopl   0x0(%rax)
  40edf0:	mov    %rcx,%rsi
  40edf3:	movl   $0x7000b,0x98(%rsi)
  40edfd:	mov    %r13,%rdi
  40ee00:	callq  4053a0 <ctl_info_flush@plt>
  40ee05:	test   %eax,%eax
  40ee07:	mov    %eax,%ebp
  40ee09:	js     40ee38 <mdf_degrade_database_with_fresh_ep+0x1a8>
  40ee0b:	lea    0x28fe(%rip),%rdi        # 411710 <__dso_handle+0x1b48>
  40ee12:	mov    %r12,%rsi
  40ee15:	xor    %eax,%eax
  40ee17:	callq  405180 <aq_printf_inner@plt>
  40ee1c:	lea    0x291d(%rip),%rdi        # 411740 <__dso_handle+0x1b78>
  40ee23:	mov    %r12,%rsi
  40ee26:	xor    %eax,%eax
  40ee28:	callq  405180 <aq_printf_inner@plt>
  40ee2d:	jmpq   40ed3e <mdf_degrade_database_with_fresh_ep+0xae>
  40ee32:	nopw   0x0(%rax,%rax,1)
  40ee38:	mov    0x21c161(%rip),%rdi        # 62afa0 <stderr@GLIBC_2.2.5>
  40ee3f:	lea    0x12ab(%rip),%rsi        # 4100f1 <__dso_handle+0x529>
  40ee46:	mov    %r12,%rdx
  40ee49:	xor    %eax,%eax
  40ee4b:	mov    (%rdi),%rdi
  40ee4e:	callq  405000 <aq_fprintf_inner@plt>
  40ee53:	jmpq   40ed3e <mdf_degrade_database_with_fresh_ep+0xae>
  40ee58:	nopl   0x0(%rax,%rax,1)
  40ee60:	mov    0x8(%rsp),%rsi
  40ee65:	jmp    40edf3 <mdf_degrade_database_with_fresh_ep+0x163>
  40ee67:	nopw   0x0(%rax,%rax,1)

000000000040ee70 <mdf_degrade_check_dpc_tenancy>:
  40ee70:	push   %r13
  40ee72:	xor    %edx,%edx
  40ee74:	xor    %esi,%esi
  40ee76:	push   %r12
  40ee78:	push   %rbp
  40ee79:	push   %rbx
  40ee7a:	sub    $0x118,%rsp
  40ee81:	callq  4050e0 <ctl_find_file_by_id@plt>
  40ee86:	test   %rax,%rax
  40ee89:	je     40f07c <mdf_degrade_check_dpc_tenancy+0x20c>
  40ee8f:	lea    0x4(%rax),%rsi
  40ee93:	mov    %rsp,%rdi
  40ee96:	mov    %rsp,%rbx
  40ee99:	callq  405040 <strcpy@plt>
  40ee9e:	mov    %rsp,%rdi
  40eea1:	callq  405540 <.plt.got>
  40eea6:	test   %eax,%eax
  40eea8:	je     40ef80 <mdf_degrade_check_dpc_tenancy+0x110>
  40eeae:	mov    %rsp,%rdi
  40eeb1:	callq  404ef0 <os_file_open_normal@plt>
  40eeb6:	cmp    $0xffffffff,%eax
  40eeb9:	mov    %eax,%ebp
  40eebb:	je     40f040 <mdf_degrade_check_dpc_tenancy+0x1d0>
  40eec1:	lea    0x21fab8(%rip),%rax        # 62e980 <bufx>
  40eec8:	lea    0x21d9b9(%rip),%r13        # 62c888 <buf>
  40eecf:	xor    %esi,%esi
  40eed1:	mov    $0x100000,%ecx
  40eed6:	mov    %ebp,%edi
  40eed8:	lea    0x1ff(%rax),%rdx
  40eedf:	and    $0xfffffffffffffe00,%rdx
  40eee6:	mov    %rdx,0x0(%r13)
  40eeea:	callq  405350 <os_file_read_by_offset@plt>
  40eeef:	test   %eax,%eax
  40eef1:	je     40f000 <mdf_degrade_check_dpc_tenancy+0x190>
  40eef7:	mov    0x0(%r13),%rdx
  40eefb:	mov    0x84(%rdx),%r12d
  40ef02:	test   $0xfff,%r12d
  40ef09:	jne    40efc0 <mdf_degrade_check_dpc_tenancy+0x150>
  40ef0f:	lea    0x0(,%r12,4),%esi
  40ef17:	mov    %r12d,%ecx
  40ef1a:	mov    %ebp,%edi
  40ef1c:	callq  405350 <os_file_read_by_offset@plt>
  40ef21:	test   %eax,%eax
  40ef23:	je     40f000 <mdf_degrade_check_dpc_tenancy+0x190>
  40ef29:	mov    0x0(%r13),%rdx
  40ef2d:	lea    0x21fa0c(%rip),%rsi        # 62e940 <group_id>
  40ef34:	lea    0x21f825(%rip),%r8        # 62e760 <file_id>
  40ef3b:	lea    0x31fc5e(%rip),%r10        # 72eba0 <page_no>
  40ef42:	movzwl (%rdx),%ecx
  40ef45:	movzwl 0x2(%rdx),%edi
  40ef49:	cmpb   $0x1,0xa98(%rdx)
  40ef50:	mov    0x4(%rdx),%r9d
  40ef54:	mov    %cx,(%rsi)
  40ef57:	mov    %edi,(%r8)
  40ef5a:	mov    %r9d,(%r10)
  40ef5d:	je     40f0b0 <mdf_degrade_check_dpc_tenancy+0x240>
  40ef63:	cmpb   $0x1,0x3d5(%rdx)
  40ef6a:	je     40f0ec <mdf_degrade_check_dpc_tenancy+0x27c>
  40ef70:	xor    %eax,%eax
  40ef72:	add    $0x118,%rsp
  40ef79:	pop    %rbx
  40ef7a:	pop    %rbp
  40ef7b:	pop    %r12
  40ef7d:	pop    %r13
  40ef7f:	retq   
  40ef80:	lea    0xff6(%rip),%rsi        # 40ff7d <__dso_handle+0x3b5>
  40ef87:	mov    %rsp,%rdx
  40ef8a:	mov    $0x4,%edi
  40ef8f:	callq  405210 <elog_report_ex@plt>
  40ef94:	mov    0x21c005(%rip),%rax        # 62afa0 <stderr@GLIBC_2.2.5>
  40ef9b:	lea    0xfdb(%rip),%rsi        # 40ff7d <__dso_handle+0x3b5>
  40efa2:	mov    %rsp,%rdx
  40efa5:	mov    (%rax),%rdi
  40efa8:	xor    %eax,%eax
  40efaa:	callq  405000 <aq_fprintf_inner@plt>
  40efaf:	mov    $0xffffff84,%eax
  40efb4:	jmp    40ef72 <mdf_degrade_check_dpc_tenancy+0x102>
  40efb6:	nopw   %cs:0x0(%rax,%rax,1)
  40efc0:	lea    0x2369(%rip),%rsi        # 411330 <__dso_handle+0x1768>
  40efc7:	mov    %rsp,%rcx
  40efca:	mov    %r12d,%edx
  40efcd:	mov    $0x4,%edi
  40efd2:	xor    %eax,%eax
  40efd4:	callq  405210 <elog_report_ex@plt>
  40efd9:	lea    0x2350(%rip),%rdi        # 411330 <__dso_handle+0x1768>
  40efe0:	mov    %rsp,%rdx
  40efe3:	mov    %r12d,%esi
  40efe6:	xor    %eax,%eax
  40efe8:	callq  405180 <aq_printf_inner@plt>
  40efed:	mov    %ebp,%edi
  40efef:	callq  405120 <os_file_close@plt>
  40eff4:	mov    $0xffffffff,%eax
  40eff9:	jmpq   40ef72 <mdf_degrade_check_dpc_tenancy+0x102>
  40effe:	xchg   %ax,%ax
  40f000:	lea    0x140d(%rip),%rsi        # 410414 <__dso_handle+0x84c>
  40f007:	mov    %rbx,%rdx
  40f00a:	mov    $0x4,%edi
  40f00f:	callq  405210 <elog_report_ex@plt>
  40f014:	mov    %rbx,%rdx
  40f017:	mov    0x21bf82(%rip),%rbx        # 62afa0 <stderr@GLIBC_2.2.5>
  40f01e:	lea    0x13ef(%rip),%rsi        # 410414 <__dso_handle+0x84c>
  40f025:	xor    %eax,%eax
  40f027:	mov    (%rbx),%rdi
  40f02a:	callq  405000 <aq_fprintf_inner@plt>
  40f02f:	mov    %ebp,%edi
  40f031:	callq  405120 <os_file_close@plt>
  40f036:	mov    $0xffffffff,%eax
  40f03b:	jmpq   40ef72 <mdf_degrade_check_dpc_tenancy+0x102>
  40f040:	lea    0x13e3(%rip),%rsi        # 41042a <__dso_handle+0x862>
  40f047:	mov    %rsp,%rdx
  40f04a:	mov    $0x4,%edi
  40f04f:	xor    %eax,%eax
  40f051:	callq  405210 <elog_report_ex@plt>
  40f056:	mov    0x21bf43(%rip),%rbp        # 62afa0 <stderr@GLIBC_2.2.5>
  40f05d:	lea    0x13c6(%rip),%rsi        # 41042a <__dso_handle+0x862>
  40f064:	mov    %rsp,%rdx
  40f067:	xor    %eax,%eax
  40f069:	mov    0x0(%rbp),%rdi
  40f06d:	callq  405000 <aq_fprintf_inner@plt>
  40f072:	mov    $0xffffee3e,%eax
  40f077:	jmpq   40ef72 <mdf_degrade_check_dpc_tenancy+0x102>
  40f07c:	lea    0x227d(%rip),%rsi        # 411300 <__dso_handle+0x1738>
  40f083:	mov    $0x4,%edi
  40f088:	callq  405210 <elog_report_ex@plt>
  40f08d:	mov    0x21bf0c(%rip),%r13        # 62afa0 <stderr@GLIBC_2.2.5>
  40f094:	lea    0x2265(%rip),%rsi        # 411300 <__dso_handle+0x1738>
  40f09b:	xor    %eax,%eax
  40f09d:	mov    0x0(%r13),%rdi
  40f0a1:	callq  405000 <aq_fprintf_inner@plt>
  40f0a6:	mov    $0xffffff84,%eax
  40f0ab:	jmpq   40ef72 <mdf_degrade_check_dpc_tenancy+0x102>
  40f0b0:	lea    0x26c1(%rip),%rsi        # 411778 <__dso_handle+0x1bb0>
  40f0b7:	mov    $0x4,%edi
  40f0bc:	xor    %eax,%eax
  40f0be:	callq  405210 <elog_report_ex@plt>
  40f0c3:	lea    0x26f6(%rip),%rsi        # 4117c0 <__dso_handle+0x1bf8>
  40f0ca:	mov    0x21bd6f(%rip),%r11        # 62ae40 <stdout@GLIBC_2.2.5>
  40f0d1:	xor    %eax,%eax
  40f0d3:	mov    (%r11),%rdi
  40f0d6:	callq  405000 <aq_fprintf_inner@plt>
  40f0db:	mov    %ebp,%edi
  40f0dd:	callq  405120 <os_file_close@plt>
  40f0e2:	mov    $0xffffffff,%eax
  40f0e7:	jmpq   40ef72 <mdf_degrade_check_dpc_tenancy+0x102>
  40f0ec:	lea    0x2275(%rip),%rsi        # 411368 <__dso_handle+0x17a0>
  40f0f3:	mov    $0x4,%edi
  40f0f8:	xor    %eax,%eax
  40f0fa:	callq  405210 <elog_report_ex@plt>
  40f0ff:	lea    0x2262(%rip),%rsi        # 411368 <__dso_handle+0x17a0>
  40f106:	jmp    40f0ca <mdf_degrade_check_dpc_tenancy+0x25a>
  40f108:	nopl   0x0(%rax,%rax,1)

000000000040f110 <mdf_degrade_database_with_INFO5>:
  40f110:	push   %rbp
  40f111:	push   %rbx
  40f112:	mov    %rdi,%rbx
  40f115:	sub    $0x128,%rsp
  40f11c:	lea    0x10(%rsp),%rbp
  40f121:	lea    0x4(%rsp),%rcx
  40f126:	lea    0x8(%rsp),%rsi
  40f12b:	mov    %rbp,%rdx
  40f12e:	callq  40dfe0 <mdf_get_ctl_info>
  40f133:	test   %eax,%eax
  40f135:	js     40f178 <mdf_degrade_database_with_INFO5+0x68>
  40f137:	mov    0x8(%rsp),%rdi
  40f13c:	mov    0x98(%rdi),%edx
  40f142:	cmp    $0x7000d,%edx
  40f148:	je     40f188 <mdf_degrade_database_with_INFO5+0x78>
  40f14a:	mov    0x21be4f(%rip),%rcx        # 62afa0 <stderr@GLIBC_2.2.5>
  40f151:	lea    0x2470(%rip),%rsi        # 4115c8 <__dso_handle+0x1a00>
  40f158:	xor    %eax,%eax
  40f15a:	mov    (%rcx),%rdi
  40f15d:	callq  405000 <aq_fprintf_inner@plt>
  40f162:	mov    0x8(%rsp),%rdi
  40f167:	callq  404ff0 <ctl_info_destory@plt>
  40f16c:	xor    %eax,%eax
  40f16e:	callq  404db0 <ctl_sys_destory@plt>
  40f173:	mov    $0xffffffff,%eax
  40f178:	add    $0x128,%rsp
  40f17f:	pop    %rbx
  40f180:	pop    %rbp
  40f181:	retq   
  40f182:	nopw   0x0(%rax,%rax,1)
  40f188:	callq  40ee70 <mdf_degrade_check_dpc_tenancy>
  40f18d:	test   %eax,%eax
  40f18f:	js     40f162 <mdf_degrade_database_with_INFO5+0x52>
  40f191:	mov    0x8(%rsp),%rsi
  40f196:	mov    %rbx,%rdi
  40f199:	movl   $0x7000c,0x98(%rsi)
  40f1a3:	callq  4053a0 <ctl_info_flush@plt>
  40f1a8:	test   %eax,%eax
  40f1aa:	mov    %eax,%ebx
  40f1ac:	js     40f1e0 <mdf_degrade_database_with_INFO5+0xd0>
  40f1ae:	lea    0x2653(%rip),%rdi        # 411808 <__dso_handle+0x1c40>
  40f1b5:	mov    %rbp,%rsi
  40f1b8:	xor    %eax,%eax
  40f1ba:	callq  405180 <aq_printf_inner@plt>
  40f1bf:	mov    0x8(%rsp),%rdi
  40f1c4:	callq  404ff0 <ctl_info_destory@plt>
  40f1c9:	xor    %eax,%eax
  40f1cb:	callq  404db0 <ctl_sys_destory@plt>
  40f1d0:	add    $0x128,%rsp
  40f1d7:	mov    %ebx,%eax
  40f1d9:	pop    %rbx
  40f1da:	pop    %rbp
  40f1db:	retq   
  40f1dc:	nopl   0x0(%rax)
  40f1e0:	mov    0x21bdb9(%rip),%rax        # 62afa0 <stderr@GLIBC_2.2.5>
  40f1e7:	lea    0xf03(%rip),%rsi        # 4100f1 <__dso_handle+0x529>
  40f1ee:	mov    %rbp,%rdx
  40f1f1:	mov    (%rax),%rdi
  40f1f4:	xor    %eax,%eax
  40f1f6:	callq  405000 <aq_fprintf_inner@plt>
  40f1fb:	jmp    40f1bf <mdf_degrade_database_with_INFO5+0xaf>
  40f1fd:	nopl   (%rax)

000000000040f200 <mdf_db_version>:
  40f200:	cmp    $0x2,%esi
  40f203:	push   %rbx
  40f204:	mov    %rdi,%rbx
  40f207:	je     40f2a8 <mdf_db_version+0xa8>
  40f20d:	jbe    40f258 <mdf_db_version+0x58>
  40f20f:	cmp    $0x3,%esi
  40f212:	je     40f240 <mdf_db_version+0x40>
  40f214:	cmp    $0x4,%esi
  40f217:	jne    40f288 <mdf_db_version+0x88>
  40f219:	callq  40f110 <mdf_degrade_database_with_INFO5>
  40f21e:	test   %eax,%eax
  40f220:	js     40f249 <mdf_db_version+0x49>
  40f222:	mov    0x21bc17(%rip),%rax        # 62ae40 <stdout@GLIBC_2.2.5>
  40f229:	lea    0x12a7(%rip),%rsi        # 4104d7 <__dso_handle+0x90f>
  40f230:	pop    %rbx
  40f231:	mov    (%rax),%rdi
  40f234:	xor    %eax,%eax
  40f236:	jmpq   405000 <aq_fprintf_inner@plt>
  40f23b:	nopl   0x0(%rax,%rax,1)
  40f240:	callq  40ec90 <mdf_degrade_database_with_fresh_ep>
  40f245:	test   %eax,%eax
  40f247:	jns    40f222 <mdf_db_version+0x22>
  40f249:	lea    0x126d(%rip),%rsi        # 4104bd <__dso_handle+0x8f5>
  40f250:	jmp    40f28f <mdf_db_version+0x8f>
  40f252:	nopw   0x0(%rax,%rax,1)
  40f258:	cmp    $0x1,%esi
  40f25b:	jne    40f288 <mdf_db_version+0x88>
  40f25d:	mov    $0x7000a,%edi
  40f262:	callq  40c7f0 <mdf_degrade_db_init>
  40f267:	xor    %eax,%eax
  40f269:	callq  40cb00 <mdf_degrade_db>
  40f26e:	mov    %rbx,%rdi
  40f271:	mov    $0x70009,%edx
  40f276:	mov    $0x7000a,%esi
  40f27b:	pop    %rbx
  40f27c:	jmpq   40c9a0 <mdf_degrade_db_version>
  40f281:	nopl   0x0(%rax)
  40f288:	lea    0x21d1(%rip),%rsi        # 411460 <__dso_handle+0x1898>
  40f28f:	mov    0x21bd0a(%rip),%rdx        # 62afa0 <stderr@GLIBC_2.2.5>
  40f296:	xor    %eax,%eax
  40f298:	pop    %rbx
  40f299:	mov    (%rdx),%rdi
  40f29c:	jmpq   405000 <aq_fprintf_inner@plt>
  40f2a1:	nopl   0x0(%rax)
  40f2a8:	callq  40eb40 <mdf_degrade_pseg_with_mgr>
  40f2ad:	test   %eax,%eax
  40f2af:	jns    40f222 <mdf_db_version+0x22>
  40f2b5:	jmp    40f249 <mdf_db_version+0x49>
  40f2b7:	nopw   0x0(%rax,%rax,1)

000000000040f2c0 <rlog_update_db_magic>:
  40f2c0:	push   %r14
  40f2c2:	mov    %rdi,%rsi
  40f2c5:	push   %r13
  40f2c7:	push   %r12
  40f2c9:	push   %rbp
  40f2ca:	push   %rbx
  40f2cb:	mov    %rdi,%rbx
  40f2ce:	lea    0x121d(%rip),%rdi        # 4104f2 <__dso_handle+0x92a>
  40f2d5:	sub    $0x10,%rsp
  40f2d9:	lea    0x21f6a0(%rip),%rax        # 62e980 <bufx>
  40f2e0:	lea    0x21d5a1(%rip),%rbp        # 62c888 <buf>
  40f2e7:	add    $0x1ff,%rax
  40f2ed:	and    $0xfffffffffffffe00,%rax
  40f2f3:	mov    %rax,0x0(%rbp)
  40f2f7:	xor    %eax,%eax
  40f2f9:	callq  405180 <aq_printf_inner@plt>
  40f2fe:	mov    %rbx,%rdi
  40f301:	callq  405540 <.plt.got>
  40f306:	test   %eax,%eax
  40f308:	je     40f450 <rlog_update_db_magic+0x190>
  40f30e:	mov    %rbx,%rdi
  40f311:	callq  404ef0 <os_file_open_normal@plt>
  40f316:	lea    0x21c127(%rip),%r12        # 62b444 <file>
  40f31d:	cmp    $0xffffffff,%eax
  40f320:	mov    %eax,(%r12)
  40f324:	je     40f4f0 <rlog_update_db_magic+0x230>
  40f32a:	mov    0x0(%rbp),%rdx
  40f32e:	xor    %esi,%esi
  40f330:	mov    $0x1000,%ecx
  40f335:	mov    %eax,%edi
  40f337:	callq  405350 <os_file_read_by_offset@plt>
  40f33c:	test   %eax,%eax
  40f33e:	je     40f49a <rlog_update_db_magic+0x1da>
  40f344:	mov    0x0(%rbp),%rcx
  40f348:	lea    0x21eef9(%rip),%rdi        # 62e248 <sig>
  40f34f:	lea    0x21f372(%rip),%r13        # 62e6c8 <ver>
  40f356:	mov    (%rcx),%edx
  40f358:	mov    %edx,(%rdi)
  40f35a:	movzwl 0x4(%rcx),%esi
  40f35e:	mov    %si,0x4(%rdi)
  40f362:	mov    0x6(%rcx),%r8d
  40f366:	lea    0x863(%rip),%rsi        # 40fbd0 <__dso_handle+0x8>
  40f36d:	movb   $0x0,0x6(%rdi)
  40f371:	movb   $0x0,0x4(%r13)
  40f376:	mov    %r8d,0x0(%r13)
  40f37a:	callq  4050f0 <strcasecmp@plt>
  40f37f:	test   %eax,%eax
  40f381:	jne    40f396 <rlog_update_db_magic+0xd6>
  40f383:	mov    %r13,%rdi
  40f386:	callq  4050a0 <rfil_ver_to_number@plt>
  40f38b:	cmp    $0x7005,%eax
  40f390:	ja     40f4d8 <rlog_update_db_magic+0x218>
  40f396:	lea    0x1172(%rip),%rdi        # 41050f <__dso_handle+0x947>
  40f39d:	mov    %rbx,%rsi
  40f3a0:	xor    %eax,%eax
  40f3a2:	callq  405180 <aq_printf_inner@plt>
  40f3a7:	xor    %eax,%eax
  40f3a9:	callq  406590 <db_mdf_exit>
  40f3ae:	mov    0x0(%rbp),%rdi
  40f3b2:	lea    0x21eea7(%rip),%r14        # 62e260 <g_dmmdf_para>
  40f3b9:	lea    0xc(%rsp),%rdx
  40f3be:	lea    0x31f81b(%rip),%r13        # 72ebe0 <db_magic>
  40f3c5:	mov    $0x1f2,%esi
  40f3ca:	mov    0x16(%rdi),%r9d
  40f3ce:	mov    0x32c(%r14),%r10d
  40f3d5:	add    $0xe,%rdi
  40f3d9:	mov    %r9d,0x0(%r13)
  40f3dd:	mov    %r10d,0x8(%rdi)
  40f3e1:	movl   $0x0,0xc(%rsp)
  40f3e9:	callq  404e40 <rfil_chksum_calc@plt>
  40f3ee:	mov    0x0(%rbp),%rdx
  40f3f2:	mov    0xc(%rsp),%edi
  40f3f6:	xor    %esi,%esi
  40f3f8:	mov    $0x1000,%ecx
  40f3fd:	mov    %edi,0xa(%rdx)
  40f400:	mov    (%r12),%edi
  40f404:	callq  404ee0 <os_file_write_by_offset@plt>
  40f409:	test   %eax,%eax
  40f40b:	mov    %eax,%ebp
  40f40d:	je     40f4c0 <rlog_update_db_magic+0x200>
  40f413:	mov    0x32c(%r14),%ecx
  40f41a:	mov    0x0(%r13),%edx
  40f41e:	lea    0x241b(%rip),%rdi        # 411840 <__dso_handle+0x1c78>
  40f425:	mov    %rbx,%rsi
  40f428:	xor    %eax,%eax
  40f42a:	callq  405180 <aq_printf_inner@plt>
  40f42f:	mov    (%r12),%edi
  40f433:	callq  405120 <os_file_close@plt>
  40f438:	add    $0x10,%rsp
  40f43c:	mov    %ebp,%eax
  40f43e:	pop    %rbx
  40f43f:	pop    %rbp
  40f440:	pop    %r12
  40f442:	pop    %r13
  40f444:	pop    %r14
  40f446:	retq   
  40f447:	nopw   0x0(%rax,%rax,1)
  40f450:	lea    0xb26(%rip),%rdi        # 40ff7d <__dso_handle+0x3b5>
  40f457:	mov    %rbx,%rsi
  40f45a:	xor    %eax,%eax
  40f45c:	callq  405180 <aq_printf_inner@plt>
  40f461:	xor    %eax,%eax
  40f463:	callq  406590 <db_mdf_exit>
  40f468:	mov    %rbx,%rdi
  40f46b:	callq  404ef0 <os_file_open_normal@plt>
  40f470:	lea    0x21bfcd(%rip),%r12        # 62b444 <file>
  40f477:	cmp    $0xffffffff,%eax
  40f47a:	mov    %eax,%edi
  40f47c:	mov    %eax,(%r12)
  40f480:	je     40f4f0 <rlog_update_db_magic+0x230>
  40f482:	mov    0x0(%rbp),%rdx
  40f486:	xor    %esi,%esi
  40f488:	mov    $0x1000,%ecx
  40f48d:	callq  405350 <os_file_read_by_offset@plt>
  40f492:	test   %eax,%eax
  40f494:	jne    40f344 <rlog_update_db_magic+0x84>
  40f49a:	lea    0xb08(%rip),%rdi        # 40ffa9 <__dso_handle+0x3e1>
  40f4a1:	mov    %rbx,%rsi
  40f4a4:	xor    %eax,%eax
  40f4a6:	callq  405180 <aq_printf_inner@plt>
  40f4ab:	xor    %eax,%eax
  40f4ad:	callq  406590 <db_mdf_exit>
  40f4b2:	jmpq   40f344 <rlog_update_db_magic+0x84>
  40f4b7:	nopw   0x0(%rax,%rax,1)
  40f4c0:	lea    0xb78(%rip),%rdi        # 41003f <__dso_handle+0x477>
  40f4c7:	xor    %eax,%eax
  40f4c9:	callq  405180 <aq_printf_inner@plt>
  40f4ce:	jmpq   40f42f <rlog_update_db_magic+0x16f>
  40f4d3:	nopl   0x0(%rax,%rax,1)
  40f4d8:	mov    %r13,%rdi
  40f4db:	callq  4050a0 <rfil_ver_to_number@plt>
  40f4e0:	cmp    $0x7007,%eax
  40f4e5:	ja     40f396 <rlog_update_db_magic+0xd6>
  40f4eb:	jmpq   40f3ae <rlog_update_db_magic+0xee>
  40f4f0:	lea    0xa9d(%rip),%rdi        # 40ff94 <__dso_handle+0x3cc>
  40f4f7:	mov    %rbx,%rsi
  40f4fa:	xor    %eax,%eax
  40f4fc:	callq  405180 <aq_printf_inner@plt>
  40f501:	xor    %eax,%eax
  40f503:	callq  406590 <db_mdf_exit>
  40f508:	mov    (%r12),%edi
  40f50c:	jmpq   40f482 <rlog_update_db_magic+0x1c2>
  40f511:	nopl   0x0(%rax,%rax,1)
  40f516:	nopw   %cs:0x0(%rax,%rax,1)

000000000040f520 <dbf_update_db_magic>:
  40f520:	push   %r15
  40f522:	mov    %rdi,%rsi
  40f525:	push   %r14
  40f527:	push   %r13
  40f529:	push   %r12
  40f52b:	push   %rbp
  40f52c:	mov    %rdi,%rbp
  40f52f:	lea    0xff5(%rip),%rdi        # 41052b <__dso_handle+0x963>
  40f536:	push   %rbx
  40f537:	sub    $0x18,%rsp
  40f53b:	lea    0x21f43e(%rip),%rax        # 62e980 <bufx>
  40f542:	lea    0x21d33f(%rip),%r12        # 62c888 <buf>
  40f549:	add    $0x1ff,%rax
  40f54f:	and    $0xfffffffffffffe00,%rax
  40f555:	mov    %rax,(%r12)
  40f559:	xor    %eax,%eax
  40f55b:	callq  405180 <aq_printf_inner@plt>
  40f560:	mov    %rbp,%rdi
  40f563:	callq  405540 <.plt.got>
  40f568:	test   %eax,%eax
  40f56a:	je     40f7e8 <dbf_update_db_magic+0x2c8>
  40f570:	mov    %rbp,%rdi
  40f573:	callq  404ef0 <os_file_open_normal@plt>
  40f578:	lea    0x21bec5(%rip),%r13        # 62b444 <file>
  40f57f:	cmp    $0xffffffff,%eax
  40f582:	mov    %eax,0x0(%r13)
  40f586:	je     40f870 <dbf_update_db_magic+0x350>
  40f58c:	mov    (%r12),%rdx
  40f590:	xor    %esi,%esi
  40f592:	mov    $0x100000,%ecx
  40f597:	mov    %eax,%edi
  40f599:	callq  405350 <os_file_read_by_offset@plt>
  40f59e:	test   %eax,%eax
  40f5a0:	je     40f832 <dbf_update_db_magic+0x312>
  40f5a6:	lea    0x21ecb3(%rip),%r14        # 62e260 <g_dmmdf_para>
  40f5ad:	cmpl   $0x1,0x328(%r14)
  40f5b5:	je     40f850 <dbf_update_db_magic+0x330>
  40f5bb:	mov    (%r12),%rbx
  40f5bf:	lea    0x21f37a(%rip),%rcx        # 62e940 <group_id>
  40f5c6:	lea    0x21f193(%rip),%rsi        # 62e760 <file_id>
  40f5cd:	lea    0x31f5cc(%rip),%r9        # 72eba0 <page_no>
  40f5d4:	movzwl (%rbx),%edx
  40f5d7:	mov    %dx,(%rcx)
  40f5da:	movzwl 0x2(%rbx),%edi
  40f5de:	test   %dx,%dx
  40f5e1:	mov    %edi,(%rsi)
  40f5e3:	mov    0x4(%rbx),%r8d
  40f5e7:	mov    %r8d,(%r9)
  40f5ea:	jne    40f5f4 <dbf_update_db_magic+0xd4>
  40f5ec:	test   %edi,%edi
  40f5ee:	je     40f7b0 <dbf_update_db_magic+0x290>
  40f5f4:	lea    0x1805(%rip),%rdi        # 410e00 <__dso_handle+0x1238>
  40f5fb:	mov    %rbp,%rsi
  40f5fe:	xor    %eax,%eax
  40f600:	callq  405180 <aq_printf_inner@plt>
  40f605:	xor    %eax,%eax
  40f607:	callq  406590 <db_mdf_exit>
  40f60c:	cmpb   $0x13,0x14(%rbx)
  40f610:	je     40f62a <dbf_update_db_magic+0x10a>
  40f612:	lea    0x224f(%rip),%rdi        # 411868 <__dso_handle+0x1ca0>
  40f619:	mov    %rbp,%rsi
  40f61c:	xor    %eax,%eax
  40f61e:	callq  405180 <aq_printf_inner@plt>
  40f623:	xor    %eax,%eax
  40f625:	callq  406590 <db_mdf_exit>
  40f62a:	mov    0x84(%rbx),%ebx
  40f630:	lea    0x21f13d(%rip),%r15        # 62e774 <page_size>
  40f637:	mov    %ebx,(%r15)
  40f63a:	test   $0xfff,%ebx
  40f640:	jne    40f64a <dbf_update_db_magic+0x12a>
  40f642:	test   %ebx,%ebx
  40f644:	jne    40f6f0 <dbf_update_db_magic+0x1d0>
  40f64a:	lea    0xef6(%rip),%rdi        # 410547 <__dso_handle+0x97f>
  40f651:	xor    %eax,%eax
  40f653:	callq  405180 <aq_printf_inner@plt>
  40f658:	xor    %eax,%eax
  40f65a:	callq  406590 <db_mdf_exit>
  40f65f:	mov    (%r15),%r10d
  40f662:	lea    0x0(,%r10,4),%ebx
  40f66a:	add    (%r12),%rbx
  40f66e:	cmpb   $0x64,0x14(%rbx)
  40f672:	je     40f715 <dbf_update_db_magic+0x1f5>
  40f678:	lea    0x2219(%rip),%rdi        # 411898 <__dso_handle+0x1cd0>
  40f67f:	mov    %rbp,%rsi
  40f682:	xor    %eax,%eax
  40f684:	callq  405180 <aq_printf_inner@plt>
  40f689:	xor    %eax,%eax
  40f68b:	callq  406590 <db_mdf_exit>
  40f690:	movzbl 0x204(%rbx),%esi
  40f697:	mov    0x2f(%rbx),%edx
  40f69a:	lea    0x31f53f(%rip),%rdi        # 72ebe0 <db_magic>
  40f6a1:	mov    0x32c(%r14),%ecx
  40f6a8:	test   %sil,%sil
  40f6ab:	mov    %edx,(%rdi)
  40f6ad:	mov    %ecx,0x2f(%rbx)
  40f6b0:	jne    40f7c8 <dbf_update_db_magic+0x2a8>
  40f6b6:	mov    %rdi,0x8(%rsp)
  40f6bb:	mov    (%r12),%rdx
  40f6bf:	xor    %esi,%esi
  40f6c1:	mov    0x0(%r13),%edi
  40f6c5:	mov    $0x100000,%ecx
  40f6ca:	callq  404ee0 <os_file_write_by_offset@plt>
  40f6cf:	test   %eax,%eax
  40f6d1:	mov    %eax,%r12d
  40f6d4:	je     40f7a0 <dbf_update_db_magic+0x280>
  40f6da:	mov    0x32c(%r14),%ecx
  40f6e1:	mov    0x8(%rsp),%rsi
  40f6e6:	jmpq   40f769 <dbf_update_db_magic+0x249>
  40f6eb:	nopl   0x0(%rax,%rax,1)
  40f6f0:	shl    $0x2,%ebx
  40f6f3:	add    (%r12),%rbx
  40f6f7:	cmpb   $0x64,0x14(%rbx)
  40f6fb:	je     40f715 <dbf_update_db_magic+0x1f5>
  40f6fd:	lea    0x2194(%rip),%rdi        # 411898 <__dso_handle+0x1cd0>
  40f704:	mov    %rbp,%rsi
  40f707:	xor    %eax,%eax
  40f709:	callq  405180 <aq_printf_inner@plt>
  40f70e:	xor    %eax,%eax
  40f710:	callq  406590 <db_mdf_exit>
  40f715:	movzbl 0x204(%rbx),%esi
  40f71c:	mov    0x2f(%rbx),%r11d
  40f720:	lea    0x31f4b9(%rip),%rdi        # 72ebe0 <db_magic>
  40f727:	mov    0x32c(%r14),%eax
  40f72e:	test   %sil,%sil
  40f731:	mov    %r11d,(%rdi)
  40f734:	mov    %eax,0x2f(%rbx)
  40f737:	jne    40f7c8 <dbf_update_db_magic+0x2a8>
  40f73d:	mov    %rdi,0x8(%rsp)
  40f742:	mov    (%r12),%rdx
  40f746:	xor    %esi,%esi
  40f748:	mov    0x0(%r13),%edi
  40f74c:	mov    $0x100000,%ecx
  40f751:	callq  404ee0 <os_file_write_by_offset@plt>
  40f756:	test   %eax,%eax
  40f758:	mov    %eax,%r12d
  40f75b:	mov    0x8(%rsp),%rsi
  40f760:	je     40f7a0 <dbf_update_db_magic+0x280>
  40f762:	mov    0x32c(%r14),%ecx
  40f769:	mov    (%rsi),%edx
  40f76b:	lea    0x20ce(%rip),%rdi        # 411840 <__dso_handle+0x1c78>
  40f772:	mov    %rbp,%rsi
  40f775:	xor    %eax,%eax
  40f777:	callq  405180 <aq_printf_inner@plt>
  40f77c:	mov    0x0(%r13),%edi
  40f780:	callq  405130 <os_file_flush@plt>
  40f785:	mov    0x0(%r13),%edi
  40f789:	callq  405120 <os_file_close@plt>
  40f78e:	add    $0x18,%rsp
  40f792:	mov    %r12d,%eax
  40f795:	pop    %rbx
  40f796:	pop    %rbp
  40f797:	pop    %r12
  40f799:	pop    %r13
  40f79b:	pop    %r14
  40f79d:	pop    %r15
  40f79f:	retq   
  40f7a0:	lea    0x898(%rip),%rdi        # 41003f <__dso_handle+0x477>
  40f7a7:	xor    %eax,%eax
  40f7a9:	callq  405180 <aq_printf_inner@plt>
  40f7ae:	jmp    40f77c <dbf_update_db_magic+0x25c>
  40f7b0:	test   %r8d,%r8d
  40f7b3:	je     40f60c <dbf_update_db_magic+0xec>
  40f7b9:	nopl   0x0(%rax)
  40f7c0:	jmpq   40f5f4 <dbf_update_db_magic+0xd4>
  40f7c5:	nopl   (%rax)
  40f7c8:	mov    (%r15),%edx
  40f7cb:	mov    %rdi,0x8(%rsp)
  40f7d0:	mov    %rbx,%rdi
  40f7d3:	callq  404de0 <os_file_gen_page_checksum@plt>
  40f7d8:	mov    0x8(%rsp),%rdi
  40f7dd:	mov    %eax,0x18(%rbx)
  40f7e0:	jmpq   40f73d <dbf_update_db_magic+0x21d>
  40f7e5:	nopl   (%rax)
  40f7e8:	lea    0x78e(%rip),%rdi        # 40ff7d <__dso_handle+0x3b5>
  40f7ef:	mov    %rbp,%rsi
  40f7f2:	xor    %eax,%eax
  40f7f4:	callq  405180 <aq_printf_inner@plt>
  40f7f9:	xor    %eax,%eax
  40f7fb:	callq  406590 <db_mdf_exit>
  40f800:	mov    %rbp,%rdi
  40f803:	callq  404ef0 <os_file_open_normal@plt>
  40f808:	lea    0x21bc35(%rip),%r13        # 62b444 <file>
  40f80f:	cmp    $0xffffffff,%eax
  40f812:	mov    %eax,%edi
  40f814:	mov    %eax,0x0(%r13)
  40f818:	je     40f870 <dbf_update_db_magic+0x350>
  40f81a:	mov    (%r12),%rdx
  40f81e:	xor    %esi,%esi
  40f820:	mov    $0x100000,%ecx
  40f825:	callq  405350 <os_file_read_by_offset@plt>
  40f82a:	test   %eax,%eax
  40f82c:	jne    40f5a6 <dbf_update_db_magic+0x86>
  40f832:	lea    0x770(%rip),%rdi        # 40ffa9 <__dso_handle+0x3e1>
  40f839:	mov    %rbp,%rsi
  40f83c:	xor    %eax,%eax
  40f83e:	callq  405180 <aq_printf_inner@plt>
  40f843:	xor    %eax,%eax
  40f845:	callq  406590 <db_mdf_exit>
  40f84a:	jmpq   40f5a6 <dbf_update_db_magic+0x86>
  40f84f:	nop
  40f850:	mov    0x118(%r14),%ebx
  40f857:	lea    0x21ef16(%rip),%r15        # 62e774 <page_size>
  40f85e:	mov    %ebx,(%r15)
  40f861:	jmpq   40f63a <dbf_update_db_magic+0x11a>
  40f866:	nopw   %cs:0x0(%rax,%rax,1)
  40f870:	lea    0x71d(%rip),%rdi        # 40ff94 <__dso_handle+0x3cc>
  40f877:	mov    %rbp,%rsi
  40f87a:	xor    %eax,%eax
  40f87c:	callq  405180 <aq_printf_inner@plt>
  40f881:	xor    %eax,%eax
  40f883:	callq  406590 <db_mdf_exit>
  40f888:	mov    0x0(%r13),%edi
  40f88c:	jmp    40f81a <dbf_update_db_magic+0x2fa>
  40f88e:	xchg   %ax,%ax

000000000040f890 <mdf_update_db_magic>:
  40f890:	push   %r14
  40f892:	lea    0xcc0(%rip),%rsi        # 410559 <__dso_handle+0x991>
  40f899:	xor    %eax,%eax
  40f89b:	push   %r13
  40f89d:	push   %r12
  40f89f:	push   %rbp
  40f8a0:	push   %rbx
  40f8a1:	mov    %rdi,%rbx
  40f8a4:	sub    $0x120,%rsp
  40f8ab:	mov    0x21b58e(%rip),%r14        # 62ae40 <stdout@GLIBC_2.2.5>
  40f8b2:	lea    0x21eee7(%rip),%r13        # 62e7a0 <fil_path>
  40f8b9:	mov    (%r14),%rdi
  40f8bc:	mov    %r13,%rdx
  40f8bf:	callq  405000 <aq_fprintf_inner@plt>
  40f8c4:	lea    0x21e995(%rip),%rax        # 62e260 <g_dmmdf_para>
  40f8cb:	mov    0x32c(%rax),%ecx
  40f8d1:	lea    -0x1(%rcx),%edx
  40f8d4:	cmp    $0xfffffffd,%edx
  40f8d7:	ja     40fac9 <mdf_update_db_magic+0x239>
  40f8dd:	cmpl   $0x1,0x328(%rax)
  40f8e4:	je     40fa50 <mdf_update_db_magic+0x1c0>
  40f8ea:	xor    %eax,%eax
  40f8ec:	callq  4050d0 <mpp_cfg_sys_mutex_create@plt>
  40f8f1:	mov    %r13,%rsi
  40f8f4:	mov    %rbx,%rdi
  40f8f7:	callq  4052d0 <ini_read_info_low@plt>
  40f8fc:	mov    %eax,%ebp
  40f8fe:	xor    %eax,%eax
  40f900:	test   %ebp,%ebp
  40f902:	js     40fad2 <mdf_update_db_magic+0x242>
  40f908:	lea    0x10(%rsp),%rbx
  40f90d:	callq  404f30 <ini_info_get@plt>
  40f912:	lea    0x1e0(%rax),%rsi
  40f919:	mov    $0x100,%edx
  40f91e:	mov    %rbx,%rdi
  40f921:	mov    %rax,%r12
  40f924:	callq  404eb0 <strncpy@plt>
  40f929:	xor    %eax,%eax
  40f92b:	movb   $0x0,0x110(%rsp)
  40f933:	callq  404f80 <mpp_cfg_sys_mutex_free@plt>
  40f938:	xor    %eax,%eax
  40f93a:	callq  404e70 <ini_enter@plt>
  40f93f:	mov    %r12,%rdi
  40f942:	callq  404ed0 <ini_clear_trash@plt>
  40f947:	xor    %eax,%eax
  40f949:	callq  404d70 <ini_leave@plt>
  40f94e:	callq  405360 <ini_mutex_free@plt>
  40f953:	xor    %eax,%eax
  40f955:	callq  405510 <ctl_sys_init@plt>
  40f95a:	xor    %esi,%esi
  40f95c:	mov    %rbx,%rdi
  40f95f:	callq  4053f0 <ctl_sys_add_file@plt>
  40f964:	lea    0x8(%rsp),%rsi
  40f969:	xor    %edx,%edx
  40f96b:	mov    %rbx,%rdi
  40f96e:	callq  404f00 <ctl_read_from_file@plt>
  40f973:	test   %eax,%eax
  40f975:	mov    %eax,%r12d
  40f978:	js     40fa88 <mdf_update_db_magic+0x1f8>
  40f97e:	mov    0x8(%rsp),%rsi
  40f983:	mov    0xc8(%rsi),%rbp
  40f98a:	test   %rbp,%rbp
  40f98d:	je     40f9e4 <mdf_update_db_magic+0x154>
  40f98f:	nop
  40f990:	movzwl 0x0(%rbp),%edi
  40f994:	cmp    $0x2,%di
  40f998:	je     40fa00 <mdf_update_db_magic+0x170>
  40f99a:	test   %di,%di
  40f99d:	jne    40f9d8 <mdf_update_db_magic+0x148>
  40f99f:	mov    0x258(%rbp),%rdi
  40f9a6:	test   %rdi,%rdi
  40f9a9:	jne    40f9bc <mdf_update_db_magic+0x12c>
  40f9ab:	jmp    40f9d8 <mdf_update_db_magic+0x148>
  40f9ad:	nopl   (%rax)
  40f9b0:	mov    0x248(%rdi),%rdi
  40f9b7:	test   %rdi,%rdi
  40f9ba:	je     40f9d8 <mdf_update_db_magic+0x148>
  40f9bc:	mov    (%rdi),%r8d
  40f9bf:	test   %r8d,%r8d
  40f9c2:	jne    40f9b0 <mdf_update_db_magic+0x120>
  40f9c4:	add    $0x4,%rdi
  40f9c8:	callq  40f520 <dbf_update_db_magic>
  40f9cd:	test   %eax,%eax
  40f9cf:	je     40fa29 <mdf_update_db_magic+0x199>
  40f9d1:	nopl   0x0(%rax)
  40f9d8:	mov    0x288(%rbp),%rbp
  40f9df:	test   %rbp,%rbp
  40f9e2:	jne    40f990 <mdf_update_db_magic+0x100>
  40f9e4:	mov    (%r14),%rdi
  40f9e7:	lea    0x1f0a(%rip),%rsi        # 4118f8 <__dso_handle+0x1d30>
  40f9ee:	mov    %r13,%rdx
  40f9f1:	xor    %eax,%eax
  40f9f3:	callq  405000 <aq_fprintf_inner@plt>
  40f9f8:	jmp    40fa2f <mdf_update_db_magic+0x19f>
  40f9fa:	nopw   0x0(%rax,%rax,1)
  40fa00:	mov    0x258(%rbp),%rbx
  40fa07:	test   %rbx,%rbx
  40fa0a:	jne    40fa1c <mdf_update_db_magic+0x18c>
  40fa0c:	jmp    40f9d8 <mdf_update_db_magic+0x148>
  40fa0e:	xchg   %ax,%ax
  40fa10:	mov    0x248(%rbx),%rbx
  40fa17:	test   %rbx,%rbx
  40fa1a:	je     40f9d8 <mdf_update_db_magic+0x148>
  40fa1c:	lea    0x4(%rbx),%rdi
  40fa20:	callq  40f2c0 <rlog_update_db_magic>
  40fa25:	test   %eax,%eax
  40fa27:	jne    40fa10 <mdf_update_db_magic+0x180>
  40fa29:	mov    $0xffffe49f,%r12d
  40fa2f:	xor    %eax,%eax
  40fa31:	callq  404db0 <ctl_sys_destory@plt>
  40fa36:	mov    %r12d,%eax
  40fa39:	add    $0x120,%rsp
  40fa40:	pop    %rbx
  40fa41:	pop    %rbp
  40fa42:	pop    %r12
  40fa44:	pop    %r13
  40fa46:	pop    %r14
  40fa48:	retq   
  40fa49:	nopl   0x0(%rax)
  40fa50:	mov    0x118(%rax),%eax
  40fa56:	test   $0xfff,%eax
  40fa5b:	jne    40fa65 <mdf_update_db_magic+0x1d5>
  40fa5d:	test   %eax,%eax
  40fa5f:	jne    40f8ea <mdf_update_db_magic+0x5a>
  40fa65:	lea    0xb0b(%rip),%rsi        # 410577 <__dso_handle+0x9af>
  40fa6c:	mov    0x21b52d(%rip),%r14        # 62afa0 <stderr@GLIBC_2.2.5>
  40fa73:	xor    %eax,%eax
  40fa75:	mov    (%r14),%rdi
  40fa78:	callq  405000 <aq_fprintf_inner@plt>
  40fa7d:	mov    $0xfffff762,%eax
  40fa82:	jmp    40fa39 <mdf_update_db_magic+0x1a9>
  40fa84:	nopl   0x0(%rax)
  40fa88:	cmp    $0xfffff771,%eax
  40fa8d:	mov    %rbx,%rdx
  40fa90:	je     40faac <mdf_update_db_magic+0x21c>
  40fa92:	mov    0x21b507(%rip),%r9        # 62afa0 <stderr@GLIBC_2.2.5>
  40fa99:	lea    0xf90(%rip),%rsi        # 410a30 <__dso_handle+0xe68>
  40faa0:	xor    %eax,%eax
  40faa2:	mov    (%r9),%rdi
  40faa5:	callq  405000 <aq_fprintf_inner@plt>
  40faaa:	jmp    40fa2f <mdf_update_db_magic+0x19f>
  40faac:	mov    0x21b4ed(%rip),%r10        # 62afa0 <stderr@GLIBC_2.2.5>
  40fab3:	lea    0x619(%rip),%rsi        # 4100d3 <__dso_handle+0x50b>
  40faba:	xor    %eax,%eax
  40fabc:	mov    (%r10),%rdi
  40fabf:	callq  405000 <aq_fprintf_inner@plt>
  40fac4:	jmpq   40fa2f <mdf_update_db_magic+0x19f>
  40fac9:	lea    0x1df8(%rip),%rsi        # 4118c8 <__dso_handle+0x1d00>
  40fad0:	jmp    40fa6c <mdf_update_db_magic+0x1dc>
  40fad2:	callq  404f80 <mpp_cfg_sys_mutex_free@plt>
  40fad7:	mov    0x21b4c2(%rip),%r11        # 62afa0 <stderr@GLIBC_2.2.5>
  40fade:	lea    0xf23(%rip),%rsi        # 410a08 <__dso_handle+0xe40>
  40fae5:	mov    %ebp,%ecx
  40fae7:	mov    %r13,%rdx
  40faea:	xor    %eax,%eax
  40faec:	mov    (%r11),%rdi
  40faef:	callq  405000 <aq_fprintf_inner@plt>
  40faf4:	mov    $0xffffff98,%eax
  40faf9:	jmpq   40fa39 <mdf_update_db_magic+0x1a9>
  40fafe:	xchg   %ax,%ax

000000000040fb00 <mdf_load_cyt>:
  40fb00:	push   %rbp
  40fb01:	mov    %rdi,%rbp
  40fb04:	push   %rbx
  40fb05:	sub    $0x8,%rsp
  40fb09:	callq  405490 <cyt_sys_init@plt>
  40fb0e:	test   %eax,%eax
  40fb10:	mov    %eax,%ebx
  40fb12:	js     40fb20 <mdf_load_cyt+0x20>
  40fb14:	add    $0x8,%rsp
  40fb18:	mov    %ebx,%eax
  40fb1a:	pop    %rbx
  40fb1b:	pop    %rbp
  40fb1c:	retq   
  40fb1d:	nopl   (%rax)
  40fb20:	mov    %rbp,%rdi
  40fb23:	callq  405470 <cyt_cache_deinit@plt>
  40fb28:	lea    0xa5c(%rip),%rdi        # 41058b <__dso_handle+0x9c3>
  40fb2f:	xor    %eax,%eax
  40fb31:	callq  405070 <blog_print_console@plt>
  40fb36:	add    $0x8,%rsp
  40fb3a:	mov    %ebx,%eax
  40fb3c:	pop    %rbx
  40fb3d:	pop    %rbp
  40fb3e:	retq   
  40fb3f:	nop

000000000040fb40 <__libc_csu_init>:
  40fb40:	push   %r15
  40fb42:	mov    %edi,%r15d
  40fb45:	push   %r14
  40fb47:	mov    %rsi,%r14
  40fb4a:	push   %r13
  40fb4c:	mov    %rdx,%r13
  40fb4f:	push   %r12
  40fb51:	lea    0x21af00(%rip),%r12        # 62aa58 <__frame_dummy_init_array_entry>
  40fb58:	push   %rbp
  40fb59:	lea    0x21af00(%rip),%rbp        # 62aa60 <__init_array_end>
  40fb60:	push   %rbx
  40fb61:	sub    %r12,%rbp
  40fb64:	xor    %ebx,%ebx
  40fb66:	sar    $0x3,%rbp
  40fb6a:	sub    $0x8,%rsp
  40fb6e:	callq  404cd8 <_init>
  40fb73:	test   %rbp,%rbp
  40fb76:	je     40fb96 <__libc_csu_init+0x56>
  40fb78:	nopl   0x0(%rax,%rax,1)
  40fb80:	mov    %r13,%rdx
  40fb83:	mov    %r14,%rsi
  40fb86:	mov    %r15d,%edi
  40fb89:	callq  *(%r12,%rbx,8)
  40fb8d:	add    $0x1,%rbx
  40fb91:	cmp    %rbp,%rbx
  40fb94:	jne    40fb80 <__libc_csu_init+0x40>
  40fb96:	add    $0x8,%rsp
  40fb9a:	pop    %rbx
  40fb9b:	pop    %rbp
  40fb9c:	pop    %r12
  40fb9e:	pop    %r13
  40fba0:	pop    %r14
  40fba2:	pop    %r15
  40fba4:	retq   
  40fba5:	nop
  40fba6:	nopw   %cs:0x0(%rax,%rax,1)

000000000040fbb0 <__libc_csu_fini>:
  40fbb0:	repz retq 

Disassembly of section .fini:

000000000040fbb4 <_fini>:
  40fbb4:	sub    $0x8,%rsp
  40fbb8:	add    $0x8,%rsp
  40fbbc:	retq   
