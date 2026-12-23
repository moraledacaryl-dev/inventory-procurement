"use client";
import {useSession} from "../../../components/SessionContext";
export function RoomUsageSettingsLink(){const {user}=useSession();return user?.role==="owner"?<a className="button secondary" href="/settings/room-usage">Room supplies</a>:null;}
