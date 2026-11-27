idf_component_register(SRCS "main.c" "app_fsm.c"
                       INCLUDE_DIRS "."
                       REQUIRES audio_in audio_out net wake power protocol)
